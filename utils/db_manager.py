import sqlite3
import os
import datetime
import logging

logger = logging.getLogger(__name__)

class DBManager:
    """Manages local SQLite Database for Outreach History"""
    
    def __init__(self):
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.db_path = os.path.join(project_root, "outreach_history.db")
        self.init_db()
        
    def get_connection(self):
        return sqlite3.connect(self.db_path)
        
    def init_db(self):
        """Create tables if they do not exist"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                # Create Campaigns table (New schema includes company_target)
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS campaigns (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT NOT NULL,
                        company_target TEXT DEFAULT 'Unknown',
                        subject_template TEXT NOT NULL,
                        total_emails INTEGER NOT NULL
                    )
                ''')
                
                # Attempt to migrate existing database gracefully
                try:
                    cursor.execute("ALTER TABLE campaigns ADD COLUMN company_target TEXT DEFAULT 'Unknown'")
                except sqlite3.OperationalError:
                    pass # Column already exists
                
                # Create Emails table
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS emails (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        campaign_id INTEGER,
                        recipient_name TEXT NOT NULL,
                        recipient_email TEXT NOT NULL,
                        status TEXT NOT NULL,
                        lead_status TEXT DEFAULT 'Outreached',
                        error_message TEXT,
                        FOREIGN KEY(campaign_id) REFERENCES campaigns(id)
                    )
                ''')
                conn.commit()
                
                # Migrate existing database gracefully for lead_status
                try:
                    cursor.execute("ALTER TABLE emails ADD COLUMN lead_status TEXT DEFAULT 'Outreached'")
                    # Set Drafted where applicable
                    cursor.execute("UPDATE emails SET lead_status = 'Drafted' WHERE status = 'Drafted'")
                    conn.commit()
                except sqlite3.OperationalError:
                    pass # Column already exists
                    
        except Exception as e:
            logger.error(f"Database initialization error: {e}")
            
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
            
    def log_email_sent(self, campaign_id, recipient_name, recipient_email, status, error_message=""):
        """Log an individual email dispatch"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                lead_status = "Drafted" if status == "Drafted" else "Outreached"
                if status == "Failed":
                    lead_status = "Failed"
                    
                cursor.execute(
                    "INSERT INTO emails (campaign_id, recipient_name, recipient_email, status, lead_status, error_message) VALUES (?, ?, ?, ?, ?, ?)",
                    (campaign_id, recipient_name, recipient_email, status, lead_status, error_message)
                )
                conn.commit()
        except Exception as e:
            logger.error(f"Error logging email: {e}")
            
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
                        "Campaign ID": row[0],
                        "Date Sent": row[1],
                        "Target Company": row[2] or "Unknown",
                        "Subject": row[3],
                        "Total Target": row[4],
                        "Successful": row[5] or 0,
                        "Failed": row[6] or 0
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
                    "SELECT id, recipient_name, recipient_email, status, lead_status, error_message FROM emails WHERE campaign_id = ?",
                    (campaign_id,)
                )
                rows = cursor.fetchall()
                emails = []
                for row in rows:
                    emails.append({
                        "ID": row[0],
                        "Name": row[1],
                        "Email": row[2],
                        "Dispatch Status": row[3],
                        "Lead Status": row[4],
                        "Error": row[5]
                    })
                return emails
        except Exception as e:
            logger.error(f"Error fetching campaign emails: {e}")
            return []

    def update_lead_status(self, email_id, new_status):
        """Update the Kanban lead status for a specific email"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE emails SET lead_status = ? WHERE id = ?",
                    (new_status, email_id)
                )
                conn.commit()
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
                    SELECT e.id, e.recipient_name, e.recipient_email, e.lead_status, c.company_target, c.timestamp 
                    FROM emails e
                    JOIN campaigns c ON e.campaign_id = c.id
                    WHERE e.lead_status != 'Failed'
                    ORDER BY c.timestamp DESC
                ''')
                rows = cursor.fetchall()
                leads = []
                for row in rows:
                    leads.append({
                        "ID": row[0],
                        "Name": row[1],
                        "Email": row[2],
                        "Status": row[3],
                        "Company": row[4],
                        "Date": row[5]
                    })
                return leads
        except Exception as e:
            logger.error(f"Error fetching all leads: {e}")
            return []
