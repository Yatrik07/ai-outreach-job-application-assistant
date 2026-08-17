"""
Configuration management for the application
"""
import os
from dotenv import load_dotenv

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_ENV_FILE = os.path.join(PROJECT_ROOT, ".env")
ENV_FILE_PATH = os.getenv("APP_ENV_FILE", DEFAULT_ENV_FILE)

# Load environment variables from a configurable runtime file when present
load_dotenv(dotenv_path=ENV_FILE_PATH)

class Settings:
    """Application settings"""
    
    # AI API Configuration
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    # Single source of truth for the model id — overridable without touching code.
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview")

    # Email Configuration
    SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")
    SENDER_PASSWORD = os.getenv("SENDER_PASSWORD", "")
    SMTP_SERVER = "smtp.gmail.com"
    SMTP_PORT = 587
    IMAP_SERVER = "imap.gmail.com"
    IMAP_PORT = 993

    # Consumer Gmail caps outbound mail around 500/day; warn before we get there.
    DAILY_SEND_LIMIT = int(os.getenv("DAILY_SEND_LIMIT", "450"))

    # Email Template Defaults
    DEFAULT_EMAIL_TEMPLATE = "{firstname}.{lastname}@company.com"
    DEFAULT_EMAIL_SUBJECT = "Personalized Outreach for {firstname}"

    # Delays
    EMAIL_SEND_DELAY = 1  # Seconds between emails (to avoid rate limiting)

    # Persistent Data Paths
    PROJECT_ROOT = PROJECT_ROOT
    ENV_FILE_PATH = ENV_FILE_PATH
    DATA_DIR = os.getenv("APP_DATA_DIR", os.path.join(PROJECT_ROOT, "data"))
    RESUMES_DIR = os.path.join(DATA_DIR, "resumes")
    SYSTEM_PROMPT_PATH = os.path.join(DATA_DIR, "system_prompt.txt")
    OUTREACH_DB_PATH = os.path.join(DATA_DIR, "outreach_history.db")
    LOG_FILE_PATH = os.path.join(DATA_DIR, "app.log")
    
    @staticmethod
    def save_credentials(email, password, gemini_key):
        """Update credentials in the .env file, preserving any other keys already there."""
        env_dir = os.path.dirname(Settings.ENV_FILE_PATH)
        if env_dir:
            os.makedirs(env_dir, exist_ok=True)

        updates = {
            "SENDER_EMAIL": email,
            "SENDER_PASSWORD": password,
            "GEMINI_API_KEY": gemini_key,
        }

        # Rewrite in place so unrelated settings (APP_DATA_DIR, GEMINI_MODEL, comments)
        # survive a save from the sidebar.
        lines = []
        if os.path.exists(Settings.ENV_FILE_PATH):
            with open(Settings.ENV_FILE_PATH, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()

        written = set()
        output = []
        for line in lines:
            key = line.split("=", 1)[0].strip() if "=" in line else ""
            if key in updates:
                output.append(f"{key}={updates[key]}")
                written.add(key)
            else:
                output.append(line)

        for key, value in updates.items():
            if key not in written:
                output.append(f"{key}={value}")

        with open(Settings.ENV_FILE_PATH, "w", encoding="utf-8") as f:
            f.write("\n".join(output) + "\n")

        try:
            os.chmod(Settings.ENV_FILE_PATH, 0o600)
        except OSError:
            pass  # Best effort; Windows ACLs don't map cleanly to POSIX modes.

        Settings.SENDER_EMAIL = email
        Settings.SENDER_PASSWORD = password
        Settings.GEMINI_API_KEY = gemini_key
