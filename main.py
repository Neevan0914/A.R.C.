"""A.R.C. entry point."""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from computer.clip_library import ClipLibrary
from computer.toolset import build_tools
from config.settings import SettingsStore, app_data_dir
from interface import theme
from interface.icon import app_icon, set_taskbar_identity
from interface.main_window import MainWindow
from utils.logs import setup_logging
from utils.single_instance import SingleInstance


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
    app.setWindowIcon(app_icon())
    return app


def main() -> int:
    setup_logging(app_data_dir())
    log = logging.getLogger("arc")
    set_taskbar_identity()
    app = create_app(sys.argv)
    if "--self-test" in sys.argv:
        from utils.self_test import run

        return run()
    instance = SingleInstance(app_data_dir())
    if not instance.is_first():
        log.info("A.R.C. is already running, so that window was shown")
        return 0
    try:
        library = ClipLibrary(app_data_dir() / "clips.json")
        window = MainWindow(SettingsStore(), build_tools(library=library), library=library)
    except Exception:
        # Started with a double-click there is no console, so say it in a window.
        log.exception("A.R.C. could not start")
        QMessageBox.critical(
            None, "A.R.C.",
            f"A.R.C. could not start. Details are in {app_data_dir() / 'arc.log'}.",
        )
        return 1
    instance.show_requested.connect(window.come_to_front)
    window.show()
    log.info("A.R.C. started")
    code = app.exec()
    log.info("A.R.C. closed")
    return code


if __name__ == "__main__":
    sys.exit(main())
