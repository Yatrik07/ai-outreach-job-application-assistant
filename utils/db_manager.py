import sqlite3
import os
import contextlib
import datetime
import logging
import json
from config.setting import Settings

logger = logging.getLogger(__name__)

# Bumped whenever the schema changes. Migrations run in order from the stored version.
SCHEMA_VERSION = 4


class DBManager:
    """Manages local SQLite Database for Outreach History"""

    def __init__(self, db_path=None):
        self.db_path = db_path or Settings.OUTREACH_DB_PATH
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self.init_db()

    @contextlib.contextmanager
    def get_connection(self):
        """Yield a configured connection and always close it.

        sqlite3's own `with conn:` only manages the transaction, so connections used
        to leak until GC. This wraps both concerns: commit on success, rollback on
        error, close either way.
        """
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA busy_timeout = 30000")
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _column_names(cursor, table):
        cursor.execute(f"PRAGMA table_info({table})")
        return {row[1] for row in cursor.fetchall()}

    def _add_column_if_missing(self, cursor, table, column, definition):
        """Idempotent ALTER that inspects the schema instead of catching errors blindly."""
        if column not in self._column_names(cursor, table):
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            return True
        return False

    def init_db(self):
        """Create tables if they do not exist and run any pending migrations."""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()

                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS campaigns (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT NOT NULL,
                        company_target TEXT DEFAULT 'Unknown',
                        subject_template TEXT NOT NULL,
                        total_emails INTEGER NOT NULL
                    )
                ''')

                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS emails (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        campaign_id INTEGER,
                        recipient_name TEXT NOT NULL,
                        recipient_email TEXT NOT NULL,
                        status TEXT NOT NULL,
                        lead_status TEXT DEFAULT 'Outreached',
                        persona TEXT DEFAULT '',
                        error_message TEXT,
                        FOREIGN KEY(campaign_id) REFERENCES campaigns(id)
                    )
                ''')

                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS ai_generations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT NOT NULL,
                        run_type TEXT NOT NULL,
                        company_name TEXT NOT NULL,
                        jd_text TEXT NOT NULL,
                        input_fingerprint TEXT,
                        resume_name TEXT,
                        resume_text_hash TEXT,
                        resume_match_method TEXT,
                        resume_match_score REAL,
                        resume_match_reason TEXT,
                        system_prompt TEXT,
                        tone TEXT,
                        custom_questions TEXT,
                        linkedin_note TEXT,
                        email_subject TEXT,
                        email_body TEXT,
                        application_answers_json TEXT,
                        cover_letter TEXT,
                        prompt_text TEXT
                    )
                ''')

                # One row per recipient persona for an outreach run. Kept in its own
                # table so ai_generations stays narrow and old rows keep working.
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS generation_variants (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        generation_id INTEGER NOT NULL,
                        persona TEXT NOT NULL,
                        linkedin_note TEXT,
                        email_subject TEXT,
                        email_body TEXT,
                        FOREIGN KEY(generation_id) REFERENCES ai_generations(id) ON DELETE CASCADE
                    )
                ''')

                # Remembers which address pattern a domain actually accepted, so the
                # next campaign at the same company skips the guessing round.
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS email_patterns (
                        domain TEXT PRIMARY KEY,
                        pattern TEXT NOT NULL,
                        confidence TEXT DEFAULT 'verified',
                        last_seen TEXT NOT NULL
                    )
                ''')

                self._run_migrations(cursor)
                self._create_indexes(cursor)

        except Exception as e:
            logger.error(f"Database initialization error: {e}")

    def _run_migrations(self, cursor):
        """Bring an existing database up to SCHEMA_VERSION."""
        cursor.execute("PRAGMA user_version")
        current = cursor.fetchone()[0]

        if current >= SCHEMA_VERSION:
            return

        # v1: company_target on campaigns (originally an untracked ALTER)
        self._add_column_if_missing(cursor, "campaigns", "company_target", "TEXT DEFAULT 'Unknown'")

        # v2: lead_status on emails, with a one-time backfill
        if self._add_column_if_missing(cursor, "emails", "lead_status", "TEXT DEFAULT 'Outreached'"):
            cursor.execute("UPDATE emails SET lead_status = 'Drafted' WHERE status = 'Drafted'")

        # v3: per-recipient persona tagging
        self._add_column_if_missing(cursor, "emails", "persona", "TEXT DEFAULT ''")

        # v4: per-email timing and threading, so follow-ups can be scheduled and can
        # reply into the original thread rather than starting a new one.
        added_sent_at = self._add_column_if_missing(cursor, "emails", "sent_at", "TEXT")
        self._add_column_if_missing(cursor, "emails", "replied_at", "TEXT")
        self._add_column_if_missing(cursor, "emails", "message_id", "TEXT")
        self._add_column_if_missing(cursor, "emails", "followup_count", "INTEGER DEFAULT 0")
        self._add_column_if_missing(cursor, "emails", "last_followup_at", "TEXT")
        if added_sent_at:
            # Existing rows have no per-email time; the campaign's timestamp is the
            # best available approximation and keeps follow-up scheduling sane.
            cursor.execute(
                "UPDATE emails SET sent_at = ("
                "  SELECT c.timestamp FROM campaigns c WHERE c.id = emails.campaign_id"
                ") WHERE sent_at IS NULL"
            )

        cursor.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        logger.info(f"Database migrated from schema v{current} to v{SCHEMA_VERSION}.")

    @staticmethod
    def _create_indexes(cursor):
        """Indexes for the joins and lookups the UI runs on every rerun."""
        statements = [
            "CREATE INDEX IF NOT EXISTS idx_emails_campaign ON emails(campaign_id)",
            "CREATE INDEX IF NOT EXISTS idx_emails_lead_status ON emails(lead_status)",
            "CREATE INDEX IF NOT EXISTS idx_emails_recipient ON emails(recipient_email)",
            "CREATE INDEX IF NOT EXISTS idx_emails_followup ON emails(status, lead_status, sent_at)",
            "CREATE INDEX IF NOT EXISTS idx_campaigns_timestamp ON campaigns(timestamp DESC)",
            "CREATE INDEX IF NOT EXISTS idx_ai_gen_fingerprint ON ai_generations(run_type, input_fingerprint)",
            "CREATE INDEX IF NOT EXISTS idx_ai_gen_listing ON ai_generations(run_type, timestamp DESC)",
            "CREATE INDEX IF NOT EXISTS idx_variants_generation ON generation_variants(generation_id)",
        ]
        for statement in statements:
            cursor.execute(statement)

    def save_ai_generation(self, run_type, company_name, jd_text, input_fingerprint="", resume_name="",
                           resume_text_hash="", system_prompt="", tone="", custom_questions="",
                           linkedin_note="", email_subject="", email_body="", application_answers=None,
                           cover_letter="", prompt_text=""):
        """Persist a successful AI generation so it can be restored without calling Gemini again."""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cursor.execute(
                    '''
                    INSERT INTO ai_generations (
                        timestamp, run_type, company_name, jd_text, input_fingerprint, resume_name,
                        resume_text_hash, system_prompt, tone, custom_questions, linkedin_note, email_subject, email_body,
                        application_answers_json, cover_letter, prompt_text
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''',
                    (
                        timestamp,
                        run_type,
                        company_name,
                        jd_text,
                        input_fingerprint,
                        resume_name,
                        resume_text_hash,
                        system_prompt,
                        tone,
                        custom_questions,
                        linkedin_note,
                        email_subject,
                        email_body,
                        json.dumps(application_answers or []),
                        cover_letter,
                        prompt_text
                    )
                )
                conn.commit()
                return cursor.lastrowid
        except Exception as e:
            logger.error(f"Error saving AI generation: {e}")
            return None

    def get_ai_generations(self, limit=100, run_type=None):
        """Return recent saved AI generations."""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                if run_type:
                    cursor.execute(
                        '''
                        SELECT * FROM ai_generations
                        WHERE run_type = ?
                        ORDER BY timestamp DESC, id DESC
                        LIMIT ?
                        ''',
                        (run_type, limit)
                    )
                else:
                    cursor.execute(
                        '''
                        SELECT * FROM ai_generations
                        ORDER BY timestamp DESC, id DESC
                        LIMIT ?
                        ''',
                        (limit,)
                    )
                rows = cursor.fetchall()
                return [self._format_ai_generation_row(row) for row in rows]
        except Exception as e:
            logger.error(f"Error fetching AI generations: {e}")
            return []

    def get_ai_generation_by_id(self, generation_id):
        """Fetch a single saved AI generation."""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM ai_generations WHERE id = ?",
                    (generation_id,)
                )
                row = cursor.fetchone()
                return self._format_ai_generation_row(row) if row else None
        except Exception as e:
            logger.error(f"Error fetching AI generation {generation_id}: {e}")
            return None

    def find_ai_generation_by_fingerprint(self, run_type, input_fingerprint):
        """Find the most recent saved run for the exact same inputs."""
        if not input_fingerprint:
            return None

        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    '''
                    SELECT * FROM ai_generations
                    WHERE run_type = ? AND input_fingerprint = ?
                    ORDER BY timestamp DESC, id DESC
                    LIMIT 1
                    ''',
                    (run_type, input_fingerprint)
                )
                row = cursor.fetchone()
                return self._format_ai_generation_row(row) if row else None
        except Exception as e:
            logger.error(f"Error searching AI generation by fingerprint: {e}")
            return None

    def delete_ai_generation(self, generation_id):
        """Delete a saved AI generation entry."""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "DELETE FROM ai_generations WHERE id = ?",
                    (generation_id,)
                )
                conn.commit()
                return cursor.rowcount > 0
        except Exception as e:
            logger.error(f"Error deleting AI generation {generation_id}: {e}")
            return False

    def save_generation_variants(self, generation_id, variants):
        """Persist one row per recipient persona for an outreach generation."""
        if not generation_id or not variants:
            return False
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM generation_variants WHERE generation_id = ?", (generation_id,))
                cursor.executemany(
                    '''
                    INSERT INTO generation_variants (generation_id, persona, linkedin_note, email_subject, email_body)
                    VALUES (?, ?, ?, ?, ?)
                    ''',
                    [
                        (
                            generation_id,
                            variant.get("persona", ""),
                            variant.get("linkedin_note", ""),
                            variant.get("email_subject", ""),
                            variant.get("email_body", ""),
                        )
                        for variant in variants
                    ],
                )
                return True
        except Exception as e:
            logger.error(f"Error saving generation variants for {generation_id}: {e}")
            return False

    def update_ai_generation_outputs(self, generation_id, **fields):
        """Overwrite the output columns of an existing saved run.

        Used when you edit a draft in the UI: the edits belong to the run you already
        have, so they update it in place rather than piling up near-duplicate rows.
        """
        allowed = {"linkedin_note", "email_subject", "email_body", "cover_letter"}
        updates = {key: value for key, value in fields.items() if key in allowed and value is not None}
        if not generation_id or not updates:
            return False

        try:
            with self.get_connection() as conn:
                assignments = ", ".join(f"{key} = ?" for key in updates)
                conn.execute(
                    f"UPDATE ai_generations SET {assignments} WHERE id = ?",
                    (*updates.values(), generation_id),
                )
                return True
        except Exception as e:
            logger.error(f"Error updating AI generation {generation_id}: {e}")
            return False

    def get_generation_variants(self, generation_id):
        """Return saved persona variants for a generation, oldest first."""
        if not generation_id:
            return []
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    '''
                    SELECT persona, linkedin_note, email_subject, email_body
                    FROM generation_variants
                    WHERE generation_id = ?
                    ORDER BY id ASC
                    ''',
                    (generation_id,),
                )
                return [
                    {
                        "persona": row["persona"],
                        "linkedin_note": row["linkedin_note"] or "",
                        "email_subject": row["email_subject"] or "",
                        "email_body": row["email_body"] or "",
                    }
                    for row in cursor.fetchall()
                ]
        except Exception as e:
            logger.error(f"Error fetching generation variants for {generation_id}: {e}")
            return []

    def remember_email_pattern(self, domain, pattern, confidence="verified"):
        """Cache the address pattern a domain accepted so later campaigns reuse it."""
        if not domain or not pattern:
            return False
        try:
            with self.get_connection() as conn:
                timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                conn.execute(
                    '''
                    INSERT INTO email_patterns (domain, pattern, confidence, last_seen)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(domain) DO UPDATE SET
                        pattern = excluded.pattern,
                        confidence = excluded.confidence,
                        last_seen = excluded.last_seen
                    ''',
                    (domain.strip().lower(), pattern, confidence, timestamp),
                )
                return True
        except Exception as e:
            logger.error(f"Error remembering email pattern for {domain}: {e}")
            return False

    def get_email_pattern(self, domain):
        """Return the remembered pattern for a domain, if any."""
        if not domain:
            return None
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT pattern, confidence, last_seen FROM email_patterns WHERE domain = ?",
                    (domain.strip().lower(),),
                )
                row = cursor.fetchone()
                if not row:
                    return None
                return {
                    "pattern": row["pattern"],
                    "confidence": row["confidence"],
                    "last_seen": row["last_seen"],
                }
        except Exception as e:
            logger.error(f"Error fetching email pattern for {domain}: {e}")
            return None

    def count_sends_since(self, since_timestamp):
        """How many emails were dispatched since a timestamp — used for the daily quota guard."""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    '''
                    SELECT COUNT(*) FROM emails e
                    JOIN campaigns c ON e.campaign_id = c.id
                    WHERE e.status = 'Success' AND c.timestamp >= ?
                    ''',
                    (since_timestamp,),
                )
                return cursor.fetchone()[0] or 0
        except Exception as e:
            logger.error(f"Error counting recent sends: {e}")
            return 0

    def _format_ai_generation_row(self, row):
        """Normalize sqlite rows into UI-friendly dictionaries."""
        if row is None:
            return None

        try:
            application_answers = json.loads(row["application_answers_json"] or "[]")
        except json.JSONDecodeError:
            application_answers = []

        return {
            "id": row["id"],
            "timestamp": row["timestamp"],
            "run_type": row["run_type"],
            "company_name": row["company_name"],
            "jd_text": row["jd_text"],
            "input_fingerprint": row["input_fingerprint"] or "",
            "resume_name": row["resume_name"] or "",
            "resume_text_hash": row["resume_text_hash"] or "",
            "resume_match_method": row["resume_match_method"] or "",
            "resume_match_score": row["resume_match_score"],
            "resume_match_reason": row["resume_match_reason"] or "",
            "system_prompt": row["system_prompt"] or "",
            "tone": row["tone"] or "",
            "custom_questions": row["custom_questions"] or "",
            "linkedin_note": row["linkedin_note"] or "",
            "email_subject": row["email_subject"] or "",
            "email_body": row["email_body"] or "",
            "application_answers": application_answers,
            "cover_letter": row["cover_letter"] or "",
            "prompt_text": row["prompt_text"] or "",
        }
            
    def create_campaign(self, company_target, subject_template, total_emails):
        """Record a new campaign in the DB"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cursor.execute(
                    "INSERT INTO campaigns (timestamp, company_target, subject_template, total_emails) VALUES (?, ?, ?, ?)",
                    (timestamp, company_target, subject_template, total_emails)
                )
                conn.commit()
                return cursor.lastrowid
        except Exception as e:
            logger.error(f"Error creating campaign: {e}")
            return None
            
    def log_email_sent(self, campaign_id, recipient_name, recipient_email, status,
                       error_message="", persona="", message_id=""):
        """Log an individual email dispatch"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                lead_status = "Drafted" if status == "Drafted" else "Outreached"
                if status == "Failed":
                    lead_status = "Failed"

                sent_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cursor.execute(
                    "INSERT INTO emails (campaign_id, recipient_name, recipient_email, status, "
                    "lead_status, persona, error_message, sent_at, message_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (campaign_id, recipient_name, recipient_email, status, lead_status,
                     persona, error_message, sent_at, message_id)
                )
        except Exception as e:
            logger.error(f"Error logging email: {e}")

    def get_followups_due(self, wait_days=2, max_followups=2, gap_days=3, max_age_days=14):
        """Contacts that are overdue a nudge.

        Due means: the email actually sent, they have not replied, the thread has not
        been closed out, enough time has passed since the send, and we have not already
        nudged them too many times or too recently.

        max_age_days stops the queue resurrecting ancient threads. Chasing someone about
        an email from two months ago reads as odd rather than diligent, and without this
        the first run would dump every historical send into the queue at once.
        """
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    '''
                    SELECT e.id, e.recipient_name, e.recipient_email, e.persona, e.sent_at,
                           e.message_id, e.followup_count, e.last_followup_at,
                           c.company_target, c.subject_template, c.id AS campaign_id
                    FROM emails e
                    JOIN campaigns c ON e.campaign_id = c.id
                    WHERE e.status = 'Success'
                      AND e.lead_status = 'Outreached'
                      AND e.replied_at IS NULL
                      AND e.sent_at IS NOT NULL
                      AND julianday('now') - julianday(e.sent_at) >= ?
                      AND julianday('now') - julianday(e.sent_at) <= ?
                      AND COALESCE(e.followup_count, 0) < ?
                      AND (
                            e.last_followup_at IS NULL
                            OR julianday('now') - julianday(e.last_followup_at) >= ?
                          )
                    ORDER BY e.sent_at ASC
                    ''',
                    (wait_days, max_age_days, max_followups, gap_days),
                )
                return [
                    {
                        "id": row["id"],
                        "name": row["recipient_name"],
                        "email": row["recipient_email"],
                        "persona": row["persona"] or "",
                        "sent_at": row["sent_at"],
                        "message_id": row["message_id"] or "",
                        "followup_count": row["followup_count"] or 0,
                        "company": row["company_target"] or "Unknown",
                        "original_subject": row["subject_template"] or "",
                        "campaign_id": row["campaign_id"],
                    }
                    for row in cursor.fetchall()
                ]
        except Exception as e:
            logger.error(f"Error fetching follow-ups due: {e}")
            return []

    def mark_followup_sent(self, email_id):
        """Record that a nudge went out, so the next one waits its turn."""
        try:
            with self.get_connection() as conn:
                now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                conn.execute(
                    "UPDATE emails SET followup_count = COALESCE(followup_count, 0) + 1, "
                    "last_followup_at = ? WHERE id = ?",
                    (now, email_id),
                )
                return True
        except Exception as e:
            logger.error(f"Error marking follow-up for {email_id}: {e}")
            return False

    def mark_replied(self, recipient_email, replied_at=None):
        """Flag every outstanding thread with this address as replied."""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                stamp = replied_at or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cursor.execute(
                    "UPDATE emails SET replied_at = ?, lead_status = 'Replied' "
                    "WHERE recipient_email = ? AND replied_at IS NULL AND lead_status = 'Outreached'",
                    (stamp, recipient_email.strip().lower()),
                )
                return cursor.rowcount
        except Exception as e:
            logger.error(f"Error marking reply from {recipient_email}: {e}")
            return 0

    def mark_bounced(self, recipient_email, detail=""):
        """Flag an address as undeliverable after a bounce came back."""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE emails SET status = 'Failed', lead_status = 'Failed', error_message = ? "
                    "WHERE recipient_email = ? AND lead_status != 'Failed'",
                    (detail or "Bounced", recipient_email.strip().lower()),
                )
                return cursor.rowcount
        except Exception as e:
            logger.error(f"Error marking bounce for {recipient_email}: {e}")
            return 0

    def get_outstanding_recipients(self, since_timestamp=None):
        """Addresses we are still waiting to hear back from."""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                if since_timestamp:
                    cursor.execute(
                        "SELECT DISTINCT recipient_email FROM emails "
                        "WHERE status = 'Success' AND replied_at IS NULL AND sent_at >= ?",
                        (since_timestamp,),
                    )
                else:
                    cursor.execute(
                        "SELECT DISTINCT recipient_email FROM emails "
                        "WHERE status = 'Success' AND replied_at IS NULL"
                    )
                return {row[0].strip().lower() for row in cursor.fetchall() if row[0]}
        except Exception as e:
            logger.error(f"Error fetching outstanding recipients: {e}")
            return set()

    def get_sent_recipients(self, campaign_id):
        """Addresses already logged for a campaign — guards against duplicate sends on rerun."""
        if not campaign_id:
            return set()
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT recipient_email FROM emails WHERE campaign_id = ? AND status != 'Failed'",
                    (campaign_id,),
                )
                return {row[0] for row in cursor.fetchall()}
        except Exception as e:
            logger.error(f"Error fetching sent recipients: {e}")
            return set()
            
    def get_campaign_history(self):
        """Fetch summary of all campaigns"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT c.id, c.timestamp, c.company_target, c.subject_template, c.total_emails,
                           SUM(CASE WHEN e.status = 'Success' THEN 1 ELSE 0 END) as sent_count,
                           SUM(CASE WHEN e.status = 'Failed' THEN 1 ELSE 0 END) as failed_count
                    FROM campaigns c
                    LEFT JOIN emails e ON c.id = e.campaign_id
                    GROUP BY c.id
                    ORDER BY c.timestamp DESC
                ''')
                rows = cursor.fetchall()
                
                # Convert to dict for pandas
                history = []
                for row in rows:
                    history.append({
                        "Campaign ID": row["id"],
                        "Date Sent": row["timestamp"],
                        "Target Company": row["company_target"] or "Unknown",
                        "Subject": row["subject_template"],
                        "Total Target": row["total_emails"],
                        "Successful": row["sent_count"] or 0,
                        "Failed": row["failed_count"] or 0
                    })
                return history
        except Exception as e:
            logger.error(f"Error fetching history: {e}")
            return []
            
    def get_emails_for_campaign(self, campaign_id):
        """Fetch individual emails for a specific campaign"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, recipient_name, recipient_email, status, lead_status, persona, error_message FROM emails WHERE campaign_id = ?",
                    (campaign_id,)
                )
                rows = cursor.fetchall()
                emails = []
                for row in rows:
                    emails.append({
                        "ID": row["id"],
                        "Name": row["recipient_name"],
                        "Email": row["recipient_email"],
                        "Persona": row["persona"] or "",
                        "Dispatch Status": row["status"],
                        "Lead Status": row["lead_status"],
                        "Error": row["error_message"]
                    })
                return emails
        except Exception as e:
            logger.error(f"Error fetching campaign emails: {e}")
            return []

    # The pipeline stages a lead can occupy. Constrained here so a typo can't
    # permanently strand a lead in a stage the board never renders.
    LEAD_STAGES = ("Drafted", "Outreached", "Replied", "Interviewing", "Offer", "Closed", "Failed")

    def update_lead_status(self, email_id, new_status):
        """Update the Kanban lead status for a specific email"""
        if new_status not in self.LEAD_STAGES:
            logger.error(f"Refusing to set unknown lead status {new_status!r}")
            return False
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE emails SET lead_status = ? WHERE id = ?",
                    (new_status, email_id)
                )
                return True
        except Exception as e:
            logger.error(f"Error updating lead status: {e}")
            return False

    def get_all_leads(self):
        """Fetch all emails for the Kanban board"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT e.id, e.recipient_name, e.recipient_email, e.lead_status, e.persona,
                           c.company_target, c.timestamp
                    FROM emails e
                    JOIN campaigns c ON e.campaign_id = c.id
                    WHERE e.lead_status != 'Failed'
                    ORDER BY c.timestamp DESC
                ''')
                rows = cursor.fetchall()
                leads = []
                for row in rows:
                    leads.append({
                        "ID": row["id"],
                        "Name": row["recipient_name"],
                        "Email": row["recipient_email"],
                        "Status": row["lead_status"],
                        "Persona": row["persona"] or "",
                        "Company": row["company_target"],
                        "Date": row["timestamp"]
                    })
                return leads
        except Exception as e:
            logger.error(f"Error fetching all leads: {e}")
            return []
