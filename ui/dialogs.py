
"""
dialogs.py
Dialogs used throughout the application UI.
"""

from PyQt6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QFileDialog,
    QTextEdit,
)
from PyQt6.QtCore import Qt


class SettingsDialog(QDialog):
    """
    Dialog for configuring Gmail credentials.
    """

    def __init__(self, parent=None, sender_email: str = "", sender_password: str = ""):
        super().__init__(parent)

        self.setWindowTitle("Settings - Email Credentials")
        self.setGeometry(100, 100, 500, 250)

        self.sender_email = sender_email
        self.sender_password = sender_password

        self.init_ui()

    def init_ui(self) -> None:
        """Initialize dialog UI."""
        layout = QVBoxLayout()

        # Email input
        email_label = QLabel("Gmail Address:")
        self.email_input = QLineEdit()
        self.email_input.setText(self.sender_email)
        self.email_input.setPlaceholderText("your-email@gmail.com")

        layout.addWidget(email_label)
        layout.addWidget(self.email_input)

        # Password input
        password_label = QLabel("Gmail App Password:")
        self.password_input = QLineEdit()
        self.password_input.setText(self.sender_password)
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("16-character app password")

        layout.addWidget(password_label)
        layout.addWidget(self.password_input)

        # Info label
        info_label = QLabel(
            "⚠️ Use a Gmail App Password, not your regular password.\n"
            "Generate it at: https://myaccount.google.com/apppasswords"
        )
        info_label.setStyleSheet("color: #ffa500; font-size: 10px;")
        info_label.setWordWrap(True)

        layout.addWidget(info_label)

        # Buttons
        button_layout = QHBoxLayout()

        save_btn = QPushButton("Save")
        save_btn.clicked.connect(self.accept)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)

        button_layout.addWidget(save_btn)
        button_layout.addWidget(cancel_btn)

        layout.addLayout(button_layout)

        self.setLayout(layout)

    def get_credentials(self) -> tuple[str, str]:
        """
        Return entered email credentials.

        Returns:
            tuple[str, str]: (email, password)
        """
        return self.email_input.text(), self.password_input.text()


class PDFSelectionDialog:
    """
    Utility class for selecting a PDF attachment.
    """

    @staticmethod
    def get_pdf_path(parent=None) -> str | None:
        """
        Open a file dialog to select a PDF file.

        Returns:
            str | None: Selected PDF file path or None if cancelled.
        """
        file_path, _ = QFileDialog.getOpenFileName(
            parent,
            "Select PDF Attachment",
            "",
            "PDF Files (*.pdf);;All Files (*)",
        )

        return file_path if file_path else None


class TemplateDialog(QDialog):
    """
    Dialog for entering an email template.
    """

    def __init__(
        self,
        parent=None,
        title: str = "Email Template",
        template: str = "",
        placeholder: str = "",
    ):
        super().__init__(parent)

        self.setWindowTitle(title)
        self.setGeometry(100, 100, 700, 500)

        self.template = template

        self.init_ui(placeholder)

    def init_ui(self, placeholder: str) -> None:
        """Initialize dialog UI."""
        layout = QVBoxLayout()

        # Information label
        info_label = QLabel(
            "Use {firstname} and {lastname} as placeholders.\n"
            "They will automatically be replaced with actual names."
        )
        info_label.setStyleSheet("color: #0d47a1; font-weight: bold;")
        info_label.setWordWrap(True)

        layout.addWidget(info_label)

        # Text editor
        self.text_edit = QTextEdit()
        self.text_edit.setText(self.template)
        self.text_edit.setPlaceholderText(placeholder)

        layout.addWidget(self.text_edit)

        # Buttons
        button_layout = QHBoxLayout()

        ok_btn = QPushButton("OK")
        ok_btn.clicked.connect(self.accept)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)

        button_layout.addWidget(ok_btn)
        button_layout.addWidget(cancel_btn)

        layout.addLayout(button_layout)

        self.setLayout(layout)

    def get_template(self) -> str:
        """
        Return the entered template text.

        Returns:
            str: Email template.
        """
        return self.text_edit.toPlainText()


class ProgressDialog(QDialog):
    """
    Dialog showing progress logs for automation.
    """

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowTitle("Processing...")
        self.setGeometry(100, 100, 600, 400)
        self.setModal(True)

        self.init_ui()

    def init_ui(self) -> None:
        """Initialize dialog UI."""
        layout = QVBoxLayout()

        # Progress log
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)

        layout.addWidget(self.log_text)

        # Close button
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)

        layout.addWidget(close_btn)

        self.setLayout(layout)

    def add_log(self, message: str) -> None:
        """
        Add a log message to the progress view.
        """
        self.log_text.append(message)

        # Auto-scroll to bottom
        scrollbar = self.log_text.verticalScrollBar()

