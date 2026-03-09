"""
Input validation utilities
"""
import re
import os

class Validators:
    """Input validators"""
    
    @staticmethod
    def validate_email(email):
        """Validate email format"""
        pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        return re.match(pattern, email) is not None
    
    @staticmethod
    def validate_email_template(template):
        """Validate email template contains placeholders"""
        return "{firstname}" in template.lower() or "{lastname}" in template.lower()
    
    @staticmethod
    def validate_pdf_path(path):
        """Validate PDF file exists"""
        if not path:
            return True  # PDF is optional
        return os.path.exists(path) and path.lower().endswith('.pdf')
    
    @staticmethod
    def validate_names(names):
        """Validate name list"""
        if not names:
            return False, "No names provided"
        
        for name in names:
            if not isinstance(name, str) or len(name.strip()) == 0:
                return False, "Invalid name format"
        
        return True, "Valid"
