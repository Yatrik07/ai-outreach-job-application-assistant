"""
Configuration management for the application
"""
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

class Settings:
    """Application settings"""
    
    # AI API Configuration
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

    # Email Configuration
    SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")
    SENDER_PASSWORD = os.getenv("SENDER_PASSWORD", "")
    SMTP_SERVER = "smtp.gmail.com"
    SMTP_PORT = 587
    
    # Browser Configuration
    BRAVE_PATH_WINDOWS = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
    BRAVE_PATH_FALLBACK = "brave"
    
    # Email Template Defaults
    DEFAULT_EMAIL_TEMPLATE = "{firstname}.{lastname}@company.com"
    DEFAULT_EMAIL_SUBJECT = "Personalized Outreach for {firstname}"
    
    # UI Configuration
    WINDOW_WIDTH = 1000
    WINDOW_HEIGHT = 800
    DARK_MODE = True
    
    # Delays
    EMAIL_SEND_DELAY = 1  # Seconds between emails (to avoid rate limiting)
    BROWSER_WAIT_TIME = 10  # Seconds to wait for browser elements
    
    # Persistent Data Paths
    DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    RESUME_PATH = os.path.join(DATA_DIR, "resume.pdf")
    SYSTEM_PROMPT_PATH = os.path.join(DATA_DIR, "system_prompt.txt")
    
    @staticmethod
    def save_credentials(email, password, gemini_key):
        """Save credentials to .env file"""
        with open(".env", "w") as f:
            f.write(f"SENDER_EMAIL={email}\n")
            f.write(f"SENDER_PASSWORD={password}\n")
            f.write(f"GEMINI_API_KEY={gemini_key}\n")
        
        Settings.SENDER_EMAIL = email
        Settings.SENDER_PASSWORD = password
        Settings.GEMINI_API_KEY = gemini_key