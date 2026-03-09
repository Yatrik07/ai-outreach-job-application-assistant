import sys
import os

# Ensure the root directory is accessible for imports (fixes ModuleNotFoundError: 'config')
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from PyQt6.QtWidgets import QApplication
from ui.main_window import LinkedInEmailAutomationUI
from utils.logger import setup_logger

def main():
    """Main entry point for the application."""
    # Setup global error handling and logging
    setup_logger()

    # Create application
    app = QApplication(sys.argv)
    app.setApplicationName("LinkedIn Email Automation")
    
    # Create and show main window
    window = LinkedInEmailAutomationUI()
    window.show()
    
    # Start event loop
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
