
"""
styles.py
Central stylesheet definitions for the application UI themes.
"""

DARK_THEME = """
QMainWindow {
    background-color: #1e1e1e;
    color: #ffffff;
}

QWidget {
    background-color: #1e1e1e;
    color: #ffffff;
}

QLabel {
    color: #ffffff;
    font-size: 11px;
}

QLineEdit {
    background-color: #2d2d2d;
    color: #ffffff;
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    padding: 5px;
    font-size: 11px;
}

QLineEdit:focus {
    border: 2px solid #0d47a1;
}

QTextEdit {
    background-color: #2d2d2d;
    color: #ffffff;
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    padding: 5px;
    font-size: 11px;
}

QTextEdit:focus {
    border: 2px solid #0d47a1;
}

QPushButton {
    background-color: #0d47a1;
    color: #ffffff;
    border: none;
    border-radius: 4px;
    padding: 8px 16px;
    font-weight: bold;
    font-size: 11px;
}

QPushButton:hover {
    background-color: #1565c0;
}

QPushButton:pressed {
    background-color: #0d3a7a;
}

QPushButton:disabled {
    background-color: #555555;
    color: #888888;
}

QPushButton#successBtn {
    background-color: #2e7d32;
}

QPushButton#successBtn:hover {
    background-color: #388e3c;
}

QPushButton#dangerBtn {
    background-color: #c62828;
}

QPushButton#dangerBtn:hover {
    background-color: #d32f2f;
}

QTabWidget::pane {
    border: 1px solid #3d3d3d;
}

QTabBar::tab {
    background-color: #2d2d2d;
    color: #ffffff;
    padding: 8px 20px;
    border: 1px solid #3d3d3d;
}

QTabBar::tab:selected {
    background-color: #0d47a1;
    color: #ffffff;
}

QComboBox {
    background-color: #2d2d2d;
    color: #ffffff;
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    padding: 5px;
    font-size: 11px;
}

QComboBox::drop-down {
    border: none;
}

QComboBox QAbstractItemView {
    background-color: #2d2d2d;
    color: #ffffff;
    selection-background-color: #0d47a1;
}

QCheckBox {
    color: #ffffff;
    font-size: 11px;
}

QCheckBox::indicator {
    width: 18px;
    height: 18px;
}

QCheckBox::indicator:unchecked {
    background-color: #2d2d2d;
    border: 1px solid #3d3d3d;
}

QCheckBox::indicator:checked {
    background-color: #0d47a1;
    border: 1px solid #0d47a1;
}

QProgressBar {
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    background-color: #2d2d2d;
    height: 20px;
}

QProgressBar::chunk {
    background-color: #0d47a1;
}

QGroupBox {
    color: #ffffff;
    border: 1px solid #3d3d3d;
    border-radius: 4px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: bold;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 3px;
}

QScrollBar:vertical {
    border: none;
    background-color: #1e1e1e;
    width: 12px;
}

QScrollBar::handle:vertical {
    background-color: #3d3d3d;
    border-radius: 6px;
    min-height: 20px;
}

QScrollBar::handle:vertical:hover {
    background-color: #4d4d4d;
}

QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {
    border: none;
    background: none;
}
"""


LIGHT_THEME = """
QMainWindow {
    background-color: #f5f5f5;
    color: #333333;
}

QWidget {
    background-color: #f5f5f5;
    color: #333333;
}

QLabel {
    color: #333333;
    font-size: 11px;
}

QLineEdit {
    background-color: #ffffff;
    color: #333333;
    border: 1px solid #cccccc;
    border-radius: 4px;
    padding: 5px;
    font-size: 11px;
}

QLineEdit:focus {
    border: 2px solid #0d47a1;
}

QTextEdit {
    background-color: #ffffff;
    color: #333333;
    border: 1px solid #cccccc;
    border-radius: 4px;
    padding: 5px;
    font-size: 11px;
}

QTextEdit:focus {
    border: 2px solid #0d47a1;
}

QPushButton {
    background-color: #0d47a1;
    color: #ffffff;
    border: none;
    border-radius: 4px;
    padding: 8px 16px;
    font-weight: bold;
    font-size: 11px;
}

QPushButton:hover {
    background-color: #1565c0;
}

QPushButton:pressed {
    background-color: #0d3a7a;
}

QPushButton:disabled {
    background-color: #cccccc;
    color: #999999;
}

QPushButton#successBtn {
    background-color: #2e7d32;
}

QPushButton#successBtn:hover {
    background-color: #388e3c;
}

QPushButton#dangerBtn {
    background-color: #c62828;
}

QPushButton#dangerBtn:hover {
    background-color: #d32f2f;
}

QTabWidget::pane {
    border: 1px solid #cccccc;
}

QTabBar::tab {
    background-color: #e0e0e0;
    color: #333333;
    padding: 8px 20px;
    border: 1px solid #cccccc;
}

QTabBar::tab:selected {
    background-color: #0d47a1;
    color: #ffffff;
}

QComboBox {
    background-color: #ffffff;
    color: #333333;
    border: 1px solid #cccccc;
    border-radius: 4px;
    padding: 5px;
    font-size: 11px;
}

QComboBox::drop-down {
    border: none;
}

QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #333333;
    selection-background-color: #0d47a1;
}

QCheckBox {
    color: #333333;
    font-size: 11px;
}

QCheckBox::indicator {
    width: 18px;
    height: 18px;
}

QCheckBox::indicator:unchecked {
    background-color: #ffffff;
    border: 1px solid #cccccc;
}

QCheckBox::indicator:checked {
    background-color: #0d47a1;
    border: 1px solid #0d47a1;
}

QProgressBar {
    border: 1px solid #cccccc;
    border-radius: 4px;
    background-color: #ffffff;
    height: 20px;
}

QProgressBar::chunk {
    background-color: #0d47a1;
}

QGroupBox {
    color: #333333;
    border: 1px solid #cccccc;
    border-radius: 4px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: bold;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 3px;
}
"""


def get_theme(dark_mode: bool = True) -> str:
    """
    Return the stylesheet based on the selected theme.

    Args:
        dark_mode (bool): If True, returns the dark theme.
                          If False, returns the light theme.

    Returns:
        str: Qt stylesheet string.
    """

