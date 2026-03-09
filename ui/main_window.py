
"""
Main application window
"""

import logging
import os
from PyQt6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QTabWidget,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QCheckBox,
    QMessageBox,
    QGroupBox,
    QComboBox,
)
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QFont

from modules.browser_extractor import LinkedInExtractor
from modules.email_generator import EmailGenerator
from modules.email_sender import EmailSender
from modules.validators import Validators
from config.setting import Settings
from ui.styles import get_theme
from ui.dialogs import SettingsDialog, PDFSelectionDialog, ProgressDialog
from utils.logger import setup_logger

logger = logging.getLogger(__name__)


class WorkerThread(QThread):
    """Worker thread that runs the automation workflow"""

    progress = pyqtSignal(str)
    finished = pyqtSignal(bool, str)

    def __init__(
        self,
        extraction_method,
        email_template,
        email_body,
        sender_email,
        sender_password,
        pdf_path,
        delay,
    ):
        super().__init__()

        self.extraction_method = extraction_method
        self.email_template = email_template
        self.email_body = email_body
        self.sender_email = sender_email
        self.sender_password = sender_password
        self.pdf_path = pdf_path
        self.delay = delay

        self.contacts = []

    def run(self):
        """Execute the automation workflow"""

        try:
            self.progress.emit("🔍 Step 1: Extracting names from LinkedIn...\n")

            if self.extraction_method == "browser":
                extractor = LinkedInExtractor(progress_callback=self.progress.emit)
                self.contacts = extractor.extract_names()

            else:
                self.progress.emit(
                    "ℹ️ Please paste names in the input field and try again."
                )
                self.finished.emit(False, "No extraction method selected")
                return

            if not self.contacts:
                self.finished.emit(False, "No contacts extracted")
                return

            self.progress.emit("\n📝 Step 2: Parsing names...\n")

            generator = EmailGenerator(progress_callback=self.progress.emit)
            self.contacts = generator.parse_names(self.contacts)

            self.progress.emit("\n📧 Step 3: Generating email addresses...\n")
            self.contacts = generator.generate_email_addresses(self.email_template)

            self.progress.emit("\n✍️ Step 4: Personalizing email bodies...\n")
            self.contacts = generator.personalize_email_bodies(self.email_body)

            self.progress.emit("\n📤 Step 5: Sending emails...\n")

            sender = EmailSender(
                self.sender_email,
                self.sender_password,
                progress_callback=self.progress.emit,
            )

            success = sender.send_emails(self.contacts, self.pdf_path, self.delay)

            if success:
                self.finished.emit(True, "✅ All emails sent successfully!")
            else:
                self.finished.emit(False, "❌ Some emails failed to send")

        except Exception as e:
            error_msg = str(e)
            logger.error(f"Workflow error: {error_msg}")
            
            if "Brave is not running in debugging mode" in error_msg:
                self.progress.emit("\n❌ CONNECTION ERROR:")
                self.progress.emit("Brave blocks automated scripts by default.")
                self.progress.emit("1. CloseALL Brave windows and tabs.")
                self.progress.emit("2. Open command prompt (cmd) and run this exact command:")
                self.progress.emit(r'   "C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe" --remote-debugging-port=9222')
                self.progress.emit("3. Log into LinkedIn, open your tabs, and try again here.")
                self.finished.emit(False, "Brave Browser Connection Error! See log for instructions.")
            else:
                self.progress.emit(f"\n❌ Error: {error_msg}")
                self.finished.emit(False, error_msg)


class LinkedInEmailAutomationUI(QMainWindow):
    """Main application window"""

    def __init__(self):
        super().__init__()

        self.setWindowTitle("LinkedIn Email Automation Tool")
        self.setGeometry(100, 100, 1200, 800)

        setup_logger()

        self.pdf_path = None
        self.worker_thread = None
        self.progress_dialog = None

        self.load_settings()
        self.init_ui()
        self.apply_theme()

    def load_settings(self):
        """Load stored credentials"""

        self.sender_email = Settings.SENDER_EMAIL
        self.sender_password = Settings.SENDER_PASSWORD

    def init_ui(self):
        """Build main UI"""

        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout()

        header = QLabel("LinkedIn Email Automation Tool")

        font = QFont()
        font.setPointSize(16)
        font.setBold(True)

        header.setFont(font)

        main_layout.addWidget(header)

        tabs = QTabWidget()

        tabs.addTab(self.create_config_tab(), "Configuration")
        tabs.addTab(self.create_templates_tab(), "Templates")
        tabs.addTab(self.create_advanced_tab(), "Advanced")

        main_layout.addWidget(tabs)

        action_layout = QHBoxLayout()

        settings_btn = QPushButton("⚙️ Settings")
        settings_btn.clicked.connect(self.open_settings)

        action_layout.addWidget(settings_btn)
        action_layout.addStretch()

        start_btn = QPushButton("▶️ Start Automation")
        start_btn.setObjectName("successBtn")
        start_btn.clicked.connect(self.start_automation)

        action_layout.addWidget(start_btn)

        main_layout.addLayout(action_layout)

        central_widget.setLayout(main_layout)

    def create_config_tab(self):
        """Create Configuration Tab"""
        widget = QWidget()
        layout = QVBoxLayout()
        
        # Extraction Group
        ext_group = QGroupBox("1. Extraction Method")
        ext_layout = QVBoxLayout()
        
        self.extraction_combo = QComboBox()
        self.extraction_combo.addItems(["From Open Browser Tabs", "Manual Entry"])
        ext_layout.addWidget(self.extraction_combo)
        ext_group.setLayout(ext_layout)
        
        # PDF Attachment Group
        pdf_group = QGroupBox("2. PDF Attachment (Optional)")
        pdf_layout = QVBoxLayout()
        
        self.pdf_label = QLabel("No PDF selected")
        
        btn_layout = QHBoxLayout()
        select_pdf_btn = QPushButton("Select PDF")
        select_pdf_btn.clicked.connect(self.select_pdf)
        clear_pdf_btn = QPushButton("Clear")
        clear_pdf_btn.clicked.connect(self.clear_pdf)
        
        btn_layout.addWidget(select_pdf_btn)
        btn_layout.addWidget(clear_pdf_btn)
        btn_layout.addStretch()
        
        pdf_layout.addWidget(self.pdf_label)
        pdf_layout.addLayout(btn_layout)
        pdf_group.setLayout(pdf_layout)
        
        layout.addWidget(ext_group)
        layout.addWidget(pdf_group)
        layout.addStretch()
        
        widget.setLayout(layout)
        return widget

    def create_templates_tab(self):
        """Create Templates Tab"""
        widget = QWidget()
        layout = QVBoxLayout()
        
        # Email Generation Template
        email_group = QGroupBox("Email Generation Template")
        email_layout = QVBoxLayout()
        
        self.email_template_input = QLineEdit()
        self.email_template_input.setText(Settings.DEFAULT_EMAIL_TEMPLATE)
        self.email_template_input.setPlaceholderText("{firstname}.{lastname}@company.com")
        
        info1 = QLabel("Placeholders: {firstname}, {lastname}")
        info1.setStyleSheet("color: #888888;")
        
        email_layout.addWidget(self.email_template_input)
        email_layout.addWidget(info1)
        email_group.setLayout(email_layout)
        
        # Email Body Template
        body_group = QGroupBox("Email Body")
        body_layout = QVBoxLayout()
        
        self.email_body_input = QTextEdit()
        self.email_body_input.setPlaceholderText("Dear {firstname},\n\nI hope you are doing well.\n\nBest regards,\nYatrikkumar Shah")
        
        info2 = QLabel("Placeholders: {firstname}, {lastname}")
        info2.setStyleSheet("color: #888888;")
        
        body_layout.addWidget(self.email_body_input)
        body_layout.addWidget(info2)
        body_group.setLayout(body_layout)
        
        layout.addWidget(email_group)
        layout.addWidget(body_group)
        
        widget.setLayout(layout)
        return widget

    def create_advanced_tab(self):
        """Create Advanced Tab"""
        widget = QWidget()
        layout = QVBoxLayout()
        
        adv_group = QGroupBox("Advanced Settings")
        adv_layout = QVBoxLayout()
        
        # Delay
        delay_layout = QHBoxLayout()
        delay_layout.addWidget(QLabel("Email Send Delay (seconds):"))
        self.delay_input = QLineEdit()
        self.delay_input.setText(str(Settings.EMAIL_SEND_DELAY))
        self.delay_input.setMaximumWidth(100)
        delay_layout.addWidget(self.delay_input)
        delay_layout.addStretch()
        
        # Theme
        theme_layout = QHBoxLayout()
        self.dark_mode_checkbox = QCheckBox("Dark Mode")
        self.dark_mode_checkbox.setChecked(Settings.DARK_MODE)
        self.dark_mode_checkbox.stateChanged.connect(self.apply_theme)
        theme_layout.addWidget(self.dark_mode_checkbox)
        theme_layout.addStretch()
        
        adv_layout.addLayout(delay_layout)
        adv_layout.addLayout(theme_layout)
        adv_group.setLayout(adv_layout)
        
        layout.addWidget(adv_group)
        layout.addStretch()
        
        widget.setLayout(layout)
        return widget

    def start_automation(self):
        """Start automation process"""

        if not self.sender_email or not self.sender_password:
            QMessageBox.warning(
                self,
                "Missing Credentials",
                "Please configure email credentials first.",
            )
            return

        email_template = self.email_template_input.text().strip()

        if not Validators.validate_email_template(email_template):
            QMessageBox.warning(self, "Invalid Template", "Invalid email template.")
            return

        email_body = self.email_body_input.toPlainText().strip()

        if not email_body:
            QMessageBox.warning(self, "Missing Email Body", "Please enter email body.")
            return

        extraction_method = (
            "browser" if self.extraction_combo.currentIndex() == 0 else "manual"
        )

        try:
            delay = float(self.delay_input.text())
        except ValueError:
            QMessageBox.warning(self, "Invalid Delay", "Delay must be numeric.")
            return

        reply = QMessageBox.question(
            self,
            "Confirm Automation",
            f"Start automation?\n\n"
            f"Extraction Method: {extraction_method}\n"
            f"Email Template: {email_template}\n"
            f"PDF Attachment: {'Yes' if self.pdf_path else 'No'}\n"
            f"Delay: {delay} seconds",
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        self.progress_dialog = ProgressDialog(self)
        self.progress_dialog.show()

        self.worker_thread = WorkerThread(
            extraction_method,
            email_template,
            email_body,
            self.sender_email,
            self.sender_password,
            self.pdf_path,
            delay,
        )

        self.worker_thread.progress.connect(self.progress_dialog.add_log)
        self.worker_thread.finished.connect(self.on_workflow_finished)

        self.worker_thread.start()

    def on_workflow_finished(self, success, message):
        """Handle workflow completion"""

        if success:
            QMessageBox.information(self, "Success", message)
        else:
            QMessageBox.warning(self, "Finished with Issues", message)

        if self.worker_thread:
            self.worker_thread.quit()
            self.worker_thread.wait()

    def open_settings(self):
        """Open settings dialog"""

        dialog = SettingsDialog(self, self.sender_email, self.sender_password)

        if dialog.exec():
            email, password = dialog.get_credentials()

            if not Validators.validate_email(email):
                QMessageBox.warning(self, "Invalid Email", "Please enter valid email.")
                return

            self.sender_email = email
            self.sender_password = password

            Settings.save_credentials(email, password)

            QMessageBox.information(self, "Saved", "Credentials updated.")

    def select_pdf(self):
        """Select PDF file"""

        file_path = PDFSelectionDialog.get_pdf_path(self)

        if file_path and Validators.validate_pdf_path(file_path):
            self.pdf_path = file_path
            self.pdf_label.setText(f"✓ {os.path.basename(file_path)}")
        else:
            QMessageBox.warning(self, "Invalid File", "Please select a valid PDF.")

    def clear_pdf(self):
        """Clear selected PDF"""

        self.pdf_path = None
        self.pdf_label.setText("No PDF selected")

    def apply_theme(self):
        """Apply selected theme"""

        dark_mode = self.dark_mode_checkbox.isChecked()
        self.setStyleSheet(get_theme(dark_mode))
