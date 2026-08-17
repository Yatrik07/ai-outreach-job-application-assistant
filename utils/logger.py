import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from config.setting import Settings

# Streamlit re-executes the whole script on every interaction. Without this guard the
# logger tore down and reopened its file handler on every keystroke.
_CONFIGURED = False


def setup_logger(log_file="app.log", log_level=logging.INFO, force=False):
    """
    Configure global logging for the application.
    Outputs to both console and a rotating log file. Safe to call repeatedly.
    """
    global _CONFIGURED
    if _CONFIGURED and not force:
        return

    log_path = Settings.LOG_FILE_PATH or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), log_file
    )
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    logger = logging.getLogger()
    logger.setLevel(log_level)

    if logger.handlers:
        logger.handlers.clear()

    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    try:
        # Cap the log instead of letting it grow without bound.
        file_handler = RotatingFileHandler(
            log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding='utf-8'
        )
        file_handler.setLevel(log_level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except Exception as e:
        print(f"Warning: Could not create log file: {e}")

    # These libraries log a lot at INFO and drown out the app's own messages.
    for noisy in ("urllib3", "playwright", "PIL", "google", "httpx", "watchdog"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    _CONFIGURED = True
    logging.info("Logger initialized.")
