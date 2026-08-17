"""
Email sending via SMTP, and drafting via IMAP.

Two things matter here beyond "does it send":

  * Connection reuse. The previous version opened a new TCP connection, ran STARTTLS
    and logged in again for every single recipient. Gmail throttles and eventually
    blocks that pattern. A campaign now uses one authenticated session.

  * Deliverability. Cold mail is scored hard. Every message gets a Date, a Message-ID,
    and a real plain-text alternative alongside the HTML, and the body is HTML-escaped
    before newlines become <br> so an ampersand in the copy can't break the markup.
"""
import contextlib
import html
import imaplib
import logging
import os
import re
import smtplib
import time
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid

from config import profile as user_profile

logger = logging.getLogger(__name__)

# Newlines in a header value let a caller inject extra headers (an extra Bcc, say).
# Recipient addresses and subjects here are derived from model output, so they get scrubbed.
_HEADER_UNSAFE = re.compile(r"[\r\n]")


class EmailSender:
    """Send emails via SMTP"""

    def __init__(self, sender_email, sender_password, smtp_server="smtp.gmail.com", smtp_port=587,
                 imap_server="imap.gmail.com", imap_port=993, progress_callback=None):
        self.sender_email = sender_email
        self.sender_password = sender_password
        self.smtp_server = smtp_server
        self.smtp_port = smtp_port
        self.imap_server = imap_server
        self.imap_port = imap_port
        self.progress_callback = progress_callback
        self.sent_count = 0
        self.failed_count = 0

        # Identity comes from the user profile, not from source code.
        profile = user_profile.load_profile()
        self.HTML_SIGNATURE = user_profile.build_html_signature(profile)
        self.TEXT_SIGNATURE = user_profile.build_text_signature(profile)

        self._smtp = None
        self._imap = None
        self._attachment_cache = {}
        # Message-ID of the most recent successful send, for threading follow-ups.
        self.last_message_id = ""

    def _log_progress(self, message):
        """Log progress"""
        logger.info(message)
        if self.progress_callback:
            self.progress_callback(message)

    # ------------------------------------------------------------------
    # Message construction
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_header(value):
        return _HEADER_UNSAFE.sub(" ", str(value or "")).strip()

    def _load_attachment(self, pdf_path):
        """Read and encode an attachment once per campaign, not once per recipient."""
        if pdf_path in self._attachment_cache:
            return self._attachment_cache[pdf_path]

        with open(pdf_path, "rb") as handle:
            part = MIMEBase("application", "pdf")
            part.set_payload(handle.read())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", "attachment", filename=os.path.basename(pdf_path))
        self._attachment_cache[pdf_path] = part
        return part

    def _build_message(self, contact, subject, pdf_path=None, in_reply_to=None):
        """Build a multipart/alternative message with a plain-text and an HTML part.

        Passing in_reply_to (the original's Message-ID) threads this message under that
        conversation, so a follow-up shows up as a bump of the original rather than as
        an unrelated new email.
        """
        recipient = self._clean_header(contact.get("email", ""))
        if not recipient:
            raise ValueError("Contact has no email address.")

        body = contact.get("emailBody")
        if body is None:
            raise ValueError(f"No email body was generated for {recipient}.")

        outer = MIMEMultipart("mixed")
        outer["From"] = self._clean_header(self.sender_email)
        outer["To"] = recipient
        outer["Subject"] = self._clean_header(subject)
        outer["Date"] = formatdate(localtime=True)
        outer["Message-ID"] = make_msgid()

        if in_reply_to:
            reference = self._clean_header(in_reply_to)
            outer["In-Reply-To"] = reference
            outer["References"] = reference

        alternative = MIMEMultipart("alternative")
        text_body = f"{body}{self.TEXT_SIGNATURE}"
        alternative.attach(MIMEText(text_body, "plain", "utf-8"))

        # Escape first, then turn newlines into breaks — otherwise '&' or '<' in the
        # copy renders as broken markup.
        html_body = html.escape(body).replace("\n", "<br>\n") + self.HTML_SIGNATURE
        alternative.attach(MIMEText(f"<div>{html_body}</div>", "html", "utf-8"))
        outer.attach(alternative)

        if pdf_path and os.path.exists(pdf_path):
            try:
                outer.attach(self._load_attachment(pdf_path))
            except Exception as e:
                logger.error(f"Could not attach PDF: {e}")

        return outer

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    def connect_smtp(self):
        """Open and authenticate one SMTP session, reused for the whole campaign."""
        if self._smtp is not None:
            return self._smtp

        server = smtplib.SMTP(self.smtp_server, self.smtp_port, timeout=30)
        server.starttls()
        server.login(self.sender_email, self.sender_password)
        self._smtp = server
        self._log_progress("SMTP session opened.")
        return server

    def _smtp_session(self):
        """Return a live session, reconnecting once if the server dropped us."""
        if self._smtp is None:
            return self.connect_smtp()
        try:
            status = self._smtp.noop()[0]
            if status == 250:
                return self._smtp
        except (smtplib.SMTPException, OSError):
            pass

        self._log_progress("SMTP session went stale; reconnecting.")
        self.close_smtp()
        return self.connect_smtp()

    def close_smtp(self):
        if self._smtp is not None:
            try:
                self._smtp.quit()
            except (smtplib.SMTPException, OSError):
                pass
            finally:
                self._smtp = None

    def connect_imap(self):
        """Open and authenticate one IMAP session for bulk drafting."""
        if self._imap is not None:
            return self._imap

        mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
        mail.login(self.sender_email, self.sender_password)
        self._imap = mail
        self._log_progress("IMAP session opened.")
        return mail

    def close_imap(self):
        if self._imap is not None:
            try:
                self._imap.logout()
            except (imaplib.IMAP4.error, OSError):
                pass
            finally:
                self._imap = None

    def close(self):
        self.close_smtp()
        self.close_imap()

    @contextlib.contextmanager
    def session(self):
        """Hold connections open for the duration of a campaign."""
        try:
            yield self
        finally:
            self.close()

    def _find_drafts_folder(self, mail):
        """Locate the Drafts mailbox via its special-use flag.

        The old code hardcoded '[Gmail]/Drafts', which does not exist on non-English
        Gmail accounts (it is '[Gmail]/Brouillons', '[Gmail]/Entwürfe', and so on) or
        on any non-Gmail provider.
        """
        try:
            status, folders = mail.list()
            if status == "OK":
                for raw in folders:
                    line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
                    if "\\Drafts" in line:
                        # The mailbox name is the last quoted or space-delimited field.
                        match = re.search(r'"([^"]*)"\s*$', line)
                        if match:
                            return match.group(1)
                        return line.split()[-1].strip('"')
        except (imaplib.IMAP4.error, OSError) as exc:
            logger.warning(f"Could not list IMAP folders: {exc}")

        return "[Gmail]/Drafts"

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------

    def send_single_email(self, contact, subject, pdf_path=None, in_reply_to=None):
        """
        Send a single email, reusing the campaign's SMTP session.
        Returns (True/False, error_message string if failed).
        The sent message's Message-ID is available afterwards as self.last_message_id.
        """
        self.last_message_id = ""
        try:
            message = self._build_message(contact, subject, pdf_path, in_reply_to)
        except ValueError as e:
            return False, str(e)

        try:
            server = self._smtp_session()
            server.send_message(message)
            self.sent_count += 1
            # Kept so the caller can store it and thread later follow-ups under it.
            self.last_message_id = message["Message-ID"] or ""
            return True, ""
        except smtplib.SMTPAuthenticationError:
            self.close_smtp()
            return False, "Authentication failed. Check your address and Gmail App Password."
        except smtplib.SMTPRecipientsRefused as e:
            self.failed_count += 1
            return False, f"Recipient refused: {e.recipients}"
        except smtplib.SMTPException as e:
            self.failed_count += 1
            self.close_smtp()
            return False, f"SMTP error: {str(e)}"
        except Exception as e:
            self.failed_count += 1
            logger.error(f"Email send error: {e}")
            return False, f"Error: {str(e)}"

    def save_to_drafts(self, contact, subject, pdf_path=None):
        """
        Save the constructed email into the account's Drafts folder via IMAP.
        Returns (True/False, error_message string if failed)
        """
        try:
            message = self._build_message(contact, subject, pdf_path)
        except ValueError as e:
            return False, str(e)

        try:
            mail = self.connect_imap()
            folder = self._find_drafts_folder(mail)
            status, response = mail.append(
                folder,
                # Flag it as a real draft; the old code passed empty flags, so Gmail
                # did not always treat the message as one.
                r"(\Draft)",
                imaplib.Time2Internaldate(time.time()),
                message.as_bytes(),
            )

            if status == "OK":
                self.sent_count += 1
                return True, ""
            self.failed_count += 1
            return False, f"IMAP append to {folder} failed: {response}"

        except imaplib.IMAP4.error as e:
            self.failed_count += 1
            self.close_imap()
            return False, f"IMAP error (an App Password is required): {str(e)}"
        except Exception as e:
            self.failed_count += 1
            logger.error(f"Draft save error: {e}")
            return False, f"Error: {str(e)}"

    def send_emails(self, contacts, pdf_path=None, delay=1):
        """Send to every contact over a single session. Returns True if none failed."""
        self._log_progress("Starting email sending process...")
        self.sent_count = 0
        self.failed_count = 0

        if not contacts:
            self._log_progress("No contacts to send emails to")
            return False

        total = len(contacts)
        with self.session():
            for idx, contact in enumerate(contacts, 1):
                address = contact.get("email", "(no address)")
                self._log_progress(f"Sending email {idx}/{total} to {address}...")

                success, error_message = self.send_single_email(
                    contact, contact.get("subject", "Personalized Outreach"), pdf_path
                )

                if success:
                    self._log_progress("  Sent.")
                else:
                    self._log_progress(f"  Failed: {error_message}")
                    if "Authentication failed" in error_message:
                        self._log_progress("  Stopping: credentials were rejected.")
                        return False

                if idx < total:
                    time.sleep(delay)

        self._log_progress(f"Complete. Sent {self.sent_count}/{total}, failed {self.failed_count}/{total}.")
        return self.failed_count == 0
