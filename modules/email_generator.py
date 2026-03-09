"""
Email address and body generation
"""
import logging

logger = logging.getLogger(__name__)

class EmailGenerator:
    """Generate personalized emails"""
    
    def __init__(self, progress_callback=None):
        self.contacts = []
        self.progress_callback = progress_callback
    
    def _log_progress(self, message):
        """Log progress"""
        logger.info(message)
        if self.progress_callback:
            self.progress_callback(message)
    
    def parse_names(self, contacts):
        """
        Parse full names into first and last names
        """
        self._log_progress("📝 Parsing names...")
        
        for contact in contacts:
            full_name = contact["fullName"].strip()
            name_parts = full_name.split()
            
            contact["firstName"] = name_parts[0]
            contact["lastName"] = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""
            
            self._log_progress(f"  • {contact['firstName']} {contact['lastName']}")
        
        self.contacts = contacts
        return contacts
    
    def generate_email_addresses(self, email_template):
        """
        Generate email addresses using template
        Template format supports: {firstname}, {lastname}, {firstname_initial}, {lastname_initial}
        """
        self._log_progress(f"📧 Generating emails with template: {email_template}")
        
        for contact in self.contacts:
            try:
                fname = contact["firstName"].lower()
                lname = contact["lastName"].lower()
                
                # Derive initials safely
                f_initial = fname[0] if fname else ""
                l_initial = lname[0] if lname else ""

                email = email_template.format(
                    firstname=fname,
                    lastname=lname,
                    firstname_initial=f_initial,
                    lastname_initial=l_initial
                )
                contact["email"] = email
                self._log_progress(f"  • {contact['firstName']} → {email}")
            except Exception as e:
                self._log_progress(f"  ✗ Error generating email for {contact['firstName']}: {e}")
        
        return self.contacts
    
    def personalize_email_bodies(self, email_body_template):
        """
        Personalize email body with first name and last name
        """
        self._log_progress("✍️  Personalizing email bodies...")
        
        for contact in self.contacts:
            try:
                personalized_body = email_body_template.format(
                    firstname=contact["firstName"],
                    lastname=contact["lastName"]
                )
                contact["emailBody"] = personalized_body
                self._log_progress(f"  ✓ {contact['firstName']}'s email personalized")
            except Exception as e:
                self._log_progress(f"  ✗ Error personalizing email for {contact['firstName']}: {e}")
        
        return self.contacts
    
    def generate_email_subject(self, subject_template):
        """
        Generate email subject with personalization
        """
        for contact in self.contacts:
            try:
                subject = subject_template.format(
                    firstname=contact["firstName"],
                    lastname=contact["lastName"]
                )
                contact["subject"] = subject
            except:
                contact["subject"] = subject_template
        
        return self.contacts
