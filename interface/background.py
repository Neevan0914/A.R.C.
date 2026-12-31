"""A.R.C. with its window closed: an icon next to the clock and the small listener."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from voice.clip_listener import ClipListener


class Background(QObject):
    clip_requested = Signal()
    open_requested = Signal()
    quit_requested = Signal()

    _heard = Signal(str)  # the name of a phrase, from tools/make_phrases.py
    _failed = Signal(str)

    def __init__(self, icon: QIcon, listener=ClipListener) -> None:
        super().__init__()
        self.active = False
        self._introduced = False
        self._listener = listener(self._heard.emit, self._failed.emit)
        self._heard.connect(self._on_heard)
        self._failed.connect(self._on_failed)
        self._menu = QMenu()
        self._menu.addAction("Open A.R.C.", self.open_requested.emit)
        self._menu.addAction("Save a clip now", self.clip_requested.emit)
        self._menu.addSeparator()
        self._menu.addAction("Quit", self.quit_requested.emit)
        self.tray = QSystemTrayIcon(icon)
        self.tray.setContextMenu(self._menu)
        self.tray.activated.connect(self._on_activated)

    @staticmethod
    def available() -> bool:
        """Without the icon there would be no way to see or quit a closed A.R.C."""
        return QSystemTrayIcon.isSystemTrayAvailable()

    def start(self) -> None:
        self.active = True
        self.tray.setToolTip("A.R.C. is listening for “Arc, clip that”")
        self.tray.show()
        self._listener.start()
        if not self._introduced:
            self._introduced = True
            self.notify(
                "Still listening for “Arc, clip that”. To quit, right-click the icon "
                "next to the clock."
            )

    def stop(self) -> None:
        self.active = False
        self._listener.stop()
        self.tray.hide()

    def notify(self, text: str) -> None:
        self.tray.showMessage("A.R.C.", text, self.tray.icon())

    def _on_heard(self, phrase: str) -> None:
        if self.active and phrase == "clip":
            self.clip_requested.emit()

    def _on_failed(self, message: str) -> None:
        if self.active:
            self.tray.setToolTip("A.R.C. is not listening")
            self.notify(f"{message} Open A.R.C. and close it again to retry.")

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.open_requested.emit()
