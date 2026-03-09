"""
Email sending via SMTP
"""
import smtplib
import time
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from email.utils import formatdate
import os
import imaplib

logger = logging.getLogger(__name__)

class EmailSender:
    """Send emails via SMTP"""
    
    def __init__(self, sender_email, sender_password, smtp_server="smtp.gmail.com", smtp_port=587, progress_callback=None):
        self.sender_email = sender_email
        self.sender_password = sender_password
        self.smtp_server = smtp_server
        self.smtp_port = smtp_port
        self.progress_callback = progress_callback
        self.sent_count = 0
        self.failed_count = 0
    
    def _log_progress(self, message):
        """Log progress"""
        logger.info(message)
        if self.progress_callback:
            self.progress_callback(message)
    
    def send_emails(self, contacts, pdf_path=None, delay=1):
        """
        Send personalized emails to all contacts
        
        Args:
            contacts: List of contact dicts with email, emailBody, subject
            pdf_path: Optional path to PDF attachment
            delay: Delay between emails (seconds) to avoid rate limiting
        """
        self._log_progress("📤 Starting email sending process...")
        self.sent_count = 0
        self.failed_count = 0
        
        if not contacts:
            self._log_progress("❌ No contacts to send emails to")
            return False
        
        total = len(contacts)
        
        for idx, contact in enumerate(contacts, 1):
            try:
                self._log_progress(f"\n📨 Sending email {idx}/{total} to {contact['email']}...")
                
                # Create email
                msg = MIMEMultipart()
                msg["From"] = self.sender_email
                msg["To"] = contact["email"]
                msg["Subject"] = contact.get("subject", "Personalized Outreach")
                
                # Attach email body
                msg.attach(MIMEText(contact["emailBody"], "plain"))
                
                # Attach PDF if provided
                if pdf_path and os.path.exists(pdf_path):
                    try:
                        with open(pdf_path, "rb") as attachment:
                            part = MIMEBase("application", "octet-stream")
                            part.set_payload(attachment.read())
                        
                        encoders.encode_base64(part)
                        part.add_header(
                            "Content-Disposition",
                            f"attachment; filename= {os.path.basename(pdf_path)}"
                        )
                        msg.attach(part)
                        self._log_progress(f"  📎 PDF attached: {os.path.basename(pdf_path)}")
                    except Exception as e:
                        self._log_progress(f"  ⚠️  Could not attach PDF: {e}")
                
                # Send email
                try:
                    server = smtplib.SMTP(self.smtp_server, self.smtp_port)
                    server.starttls()
                    server.login(self.sender_email, self.sender_password)
                    server.send_message(msg)
                    server.quit()
                    
                    self.sent_count += 1
                    self._log_progress(f"  ✅ Email sent successfully!")
                    
                except smtplib.SMTPAuthenticationError:
                    self.failed_count += 1
                    self._log_progress(f"  ❌ Authentication failed. Check email and password.")
                    return False
                
                except smtplib.SMTPException as e:
                    self.failed_count += 1
                    self._log_progress(f"  ❌ SMTP error: {str(e)}")
                
                # Delay to avoid rate limiting
                if idx < total:
                    self._log_progress(f"  ⏳ Waiting {delay} second(s) before next email...")
                    time.sleep(delay)
                    
            except Exception as e:
                self.failed_count += 1
                self._log_progress(f"  ❌ Error sending to {contact['email']}: {str(e)}")
                logger.error(f"Email send error: {e}")
        
        # Summary
        self._log_progress("\n" + "="*60)
        self._log_progress(f"✅ SENDING COMPLETE!")
        self._log_progress(f"   Sent: {self.sent_count}/{total}")
        self._log_progress(f"   Failed: {self.failed_count}/{total}")
        self._log_progress("="*60)
        
        return self.failed_count == 0

    def send_single_email(self, contact, subject, pdf_path=None):
        """
        Send a single email (Useful for explicit UI control and step-by-step dispatch)
        Returns (True/False, error_message string if failed)
        """
        try:
            msg = MIMEMultipart()
            msg["From"] = self.sender_email
            msg["To"] = contact["email"]
            msg["Subject"] = subject
            
            # Attach email body
            msg.attach(MIMEText(contact["emailBody"], "plain"))
            
            # Attach PDF if provided
            if pdf_path and os.path.exists(pdf_path):
                try:
                    with open(pdf_path, "rb") as attachment:
                        part = MIMEBase("application", "octet-stream")
                        part.set_payload(attachment.read())
                    
                    encoders.encode_base64(part)
                    part.add_header(
                        "Content-Disposition",
                        f"attachment; filename= {os.path.basename(pdf_path)}"
                    )
                    msg.attach(part)
                except Exception as e:
                    logger.error(f"Could not attach PDF: {e}")
            
            server = smtplib.SMTP(self.smtp_server, self.smtp_port)
            server.starttls()
            server.login(self.sender_email, self.sender_password)
            server.send_message(msg)
            server.quit()
            
            return True, ""
            
        except smtplib.SMTPAuthenticationError:
            return False, "Authentication failed. Check email and password."
        except smtplib.SMTPException as e:
            return False, f"SMTP error: {str(e)}"
        except Exception as e:
            logger.error(f"Email send error: {e}")
            return False, f"Error: {str(e)}"

    def save_to_drafts(self, contact, subject, pdf_path=None):
        """
        Saves the fully constructed email directly into the Gmail 'Drafts' folder via IMAP.
        Returns (True/False, error_message string if failed)
        """
        try:
            msg = MIMEMultipart()
            msg["From"] = self.sender_email
            msg["To"] = contact["email"]
            msg["Subject"] = subject
            msg["Date"] = formatdate(localtime=True)
            
            # Attach email body
            msg.attach(MIMEText(contact["emailBody"], "plain"))
            
            # Attach PDF if provided
            if pdf_path and os.path.exists(pdf_path):
                try:
                    with open(pdf_path, "rb") as attachment:
                        part = MIMEBase("application", "octet-stream")
                        part.set_payload(attachment.read())
                    
                    encoders.encode_base64(part)
                    part.add_header(
                        "Content-Disposition",
                        f"attachment; filename= {os.path.basename(pdf_path)}"
                    )
                    msg.attach(part)
                except Exception as e:
                    logger.error(f"Could not attach PDF for draft: {e}")
            
            # Convert to raw string bytes
            raw_email = msg.as_bytes()
            
            # Connect to Gmail IMAP
            mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
            mail.login(self.sender_email, self.sender_password)
            
            # Append to Drafts folder
            status, response = mail.append('[Gmail]/Drafts', '', imaplib.Time2Internaldate(time.time()), raw_email)
            mail.logout()
            
            if status == 'OK':
                return True, ""
            else:
                return False, f"IMAP Append Failed: {response}"
                
        except imaplib.IMAP4.error as e:
            return False, f"IMAP Authentication failed (Use an App Password): {str(e)}"
        except Exception as e:
            logger.error(f"Draft save error: {e}")
            return False, f"Error: {str(e)}"
