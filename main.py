"""A.R.C. entry point."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from computer.toolset import build_tools
from config.settings import SettingsStore, app_data_dir
from interface import theme
from interface.main_window import MainWindow
from utils.logs import setup_logging


def create_app(argv: list[str]) -> QApplication:
    app = QApplication(argv)
    app.setApplicationName("A.R.C.")
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)  # Also darkens the title bar.
    font = QFont()
    font.setFamilies(theme.FONTS)
    app.setFont(font)
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Link, QColor(theme.CYAN))
    app.setPalette(palette)
    app.setStyleSheet(theme.STYLESHEET)
    return app


def main() -> int:
    setup_logging(app_data_dir())
    app = create_app(sys.argv)
    window = MainWindow(SettingsStore(), build_tools())
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
