import logging
import os
import sys

def setup_logger(log_file="app.log", log_level=logging.INFO):
    """
    Configure global logging for the application.
    Outputs to both console and a log file.
    """
    # Create logs directory if it doesn't exist
    logs_dir = os.path.dirname(os.path.abspath(__file__))
    log_path = os.path.join(os.path.dirname(logs_dir), log_file)
    
    # Configure root logger
    logger = logging.getLogger()
    logger.setLevel(log_level)
    
    # Remove existing handlers to avoid duplicates
    if logger.handlers:
        logger.handlers.clear()
        
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    
    # File handler
    try:
        file_handler = logging.FileHandler(log_path, encoding='utf-8')
        file_handler.setLevel(log_level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except Exception as e:
        print(f"Warning: Could not create log file: {e}")
        
    logging.info("Logger initialized.")
