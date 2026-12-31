"""Colours and the application stylesheet."""

from pathlib import Path

_ASSETS = (Path(__file__).parent / "assets").as_posix()

BACKGROUND = "#0b111c"
PANEL = "#101927"
RAISED = "#172235"
BORDER = "#1f2d44"
TEXT = "#e8eef7"
MUTED = "#8fa0b8"
CYAN = "#3fd0ee"
BLUE = "#3b82f6"
AMBER = "#f2b65a"
RED = "#f2727f"

def asset(name: str) -> str:
    return f"{_ASSETS}/{name}"


FONTS = ["Segoe UI Variable Text", "Segoe UI", "Inter", "Noto Sans"]

STYLESHEET = f"""
QWidget {{ color: {TEXT}; font-size: 14px; }}
QMainWindow, #root {{ background: {BACKGROUND}; }}
QLabel {{ background: transparent; }}

#header {{ border-bottom: 1px solid {BORDER}; }}
#wordmark {{ font-size: 20px; font-weight: 600; letter-spacing: 4px; }}
#tagline, #muted {{ color: {MUTED}; font-size: 13px; }}
#panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px; }}
#settingsPanel {{ background: {PANEL}; border-left: 1px solid {BORDER}; }}
#panelTitle {{ font-size: 15px; font-weight: 600; }}
#figure {{ font-size: 15px; font-weight: 600; }}
#meterValue {{ font-size: 20px; font-weight: 600; }}
#stateLabel {{ font-size: 15px; font-weight: 500; }}
#speaker {{ color: {MUTED}; font-size: 12px; font-weight: 600; }}
#errorText {{ color: {RED}; font-size: 13px; }}
#banner {{ background: #2a2418; border: 1px solid #55441f; border-radius: 10px; }}
#banner QLabel {{ color: {AMBER}; font-size: 13px; }}

#confirmCard {{ background: #2a2418; border: 1px solid #7a6128; border-radius: 12px; }}
#confirmTitle {{ font-size: 15px; font-weight: 600; }}
#historyTitle {{ font-size: 13px; }}
#historyDetail {{ color: {MUTED}; font-size: 12px; }}

#userMessage {{ background: #15304f; border: 1px solid #21456f; border-radius: 12px; }}
#errorMessage {{ background: #2b1a22; border: 1px solid #57303b; border-radius: 12px; }}
#assistantMessage {{ background: transparent; border: none; }}
QTextBrowser {{
    background: transparent; border: none; selection-background-color: {BLUE};
}}

QPushButton#mic {{ padding: 0; }}
QPushButton#mic:checked {{ background: {CYAN}; border-color: {CYAN}; }}

#composer {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px; }}
#composer[focused="true"] {{ border-color: {CYAN}; }}
QPlainTextEdit {{
    background: transparent; border: none; selection-background-color: {BLUE};
}}

QPushButton {{
    background: {RAISED}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 7px 14px;
}}
QPushButton:hover {{ border-color: #35507a; background: #1c2a42; }}
QPushButton:pressed {{ background: {PANEL}; }}
QPushButton:focus {{ border-color: {CYAN}; }}
QPushButton:disabled {{ color: #5d6d85; background: {PANEL}; }}
QPushButton#listItem {{ text-align: left; }}
#sliderValue {{ color: {CYAN}; font-size: 13px; font-weight: 600; }}
QSlider {{ min-height: 24px; }}
QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: #2a3b57; }}
QSlider::sub-page:horizontal {{ border-radius: 2px; background: {CYAN}; }}
QSlider::handle:horizontal {{
    width: 14px; margin: -6px 0; border-radius: 8px;
    background: {TEXT}; border: 1px solid {BORDER};
}}
QSlider::handle:horizontal:hover {{ border-color: {CYAN}; }}
QSlider::handle:horizontal:focus {{ background: {CYAN}; border-color: {TEXT}; }}
#clipList {{ background: transparent; border: none; outline: none; }}
#listRow {{ background: {BACKGROUND}; border: 1px solid {BORDER}; border-radius: 8px; }}
#countdown {{ color: {CYAN}; font-size: 13px; }}
QPushButton#cancelReminder {{
    padding: 0; border: none; background: transparent; color: {MUTED}; font-size: 16px;
}}
QPushButton#cancelReminder:hover, QPushButton#cancelReminder:focus {{
    color: {TEXT}; background: {RAISED};
}}
QPushButton#small {{ padding: 3px 8px; font-size: 12px; }}
QPushButton#primary {{
    background: {CYAN}; color: #06222b; border: 1px solid {CYAN}; font-weight: 600;
}}
QPushButton#primary:hover {{ background: #6bdcf3; }}
QPushButton#primary:focus {{ border-color: {TEXT}; }}
QPushButton#primary:disabled {{
    background: {RAISED}; border-color: {BORDER}; color: #5d6d85;
}}

QLineEdit, QComboBox {{
    background: {BACKGROUND}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 8px 10px; selection-background-color: {BLUE};
}}
QLineEdit:focus, QComboBox:focus {{ border-color: {CYAN}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{_ASSETS}/chevron.svg"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {RAISED}; border: 1px solid {BORDER};
    selection-background-color: #24446b; outline: none;
}}
QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 4px;
    background: {BACKGROUND}; border: 1px solid #3a5074;
}}
QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color: {CYAN}; }}
QCheckBox::indicator:checked {{
    background: {CYAN}; border-color: {CYAN}; image: url("{_ASSETS}/check.svg");
}}

QScrollArea, #messageList {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2a3b57; border-radius: 3px; min-height: 32px; }}
QScrollBar::handle:vertical:hover {{ background: #3a5074; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}
"""
