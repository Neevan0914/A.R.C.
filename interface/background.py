"""A.R.C. with its window closed: an icon next to the clock and the small listener."""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from voice.clip_listener import ClipListener


ALERT_MS = 20_000  # Windows removes a notification together with its icon.


class Background(QObject):
    clip_requested = Signal()
    open_requested = Signal()
    quit_requested = Signal()

    _heard = Signal(str)  # the name of a phrase, from tools/make_phrases.py
    _failed = Signal(str)

    def __init__(self, icon: QIcon, listener=ClipListener) -> None:
        super().__init__()
        self.active = False
        self._introduced: set[str] = set()
        self._listening = False
        self._listener = listener(self._heard.emit, self._failed.emit)
        self._heard.connect(self._on_heard)
        self._failed.connect(self._on_failed)
        self._menu = QMenu()
        self._menu.addAction("Open A.R.C.", self.open_requested.emit)
        self._save = self._menu.addAction("Save a clip now", self.clip_requested.emit)
        self._menu.addSeparator()
        self._menu.addAction("Quit", self.quit_requested.emit)
        self.tray = QSystemTrayIcon(icon)
        self.tray.setContextMenu(self._menu)
        self.tray.activated.connect(self._on_activated)
        self.tray.messageClicked.connect(self.open_requested)
        self._alert_over = QTimer(self, singleShot=True, interval=ALERT_MS)
        self._alert_over.timeout.connect(self._end_alert)

    @staticmethod
    def available() -> bool:
        """Without the icon there would be no way to see or quit a closed A.R.C."""
        return QSystemTrayIcon.isSystemTrayAvailable()

    def start(self, listen: bool = True, otherwise: str = "waiting for your reminders") -> None:
        """Without `listen` the microphone stays off. `otherwise` says why it stays then."""
        self.active, self._listening = True, listen
        doing = "listening for “Arc, clip that”" if listen else otherwise
        self.tray.setToolTip(f"A.R.C. is {doing}")
        self._save.setVisible(listen)
        self.tray.show()
        if listen:
            self._listener.start()
        if doing not in self._introduced:
            self._introduced.add(doing)
            self.notify(f"Still {doing}. To quit, right-click the icon next to the clock.")

    def stop(self) -> None:
        self.active = False
        self._listener.stop()
        self.tray.hide()

    def alert(self, text: str) -> None:
        """A notification, also while the window is open and there is no icon."""
        if not self.active:
            self.tray.setToolTip("A.R.C.")
            self._save.setVisible(False)
            self.tray.show()
            self._alert_over.start()
        self.notify(text)

    def _end_alert(self) -> None:
        if not self.active:
            self.tray.hide()

    def notify(self, text: str) -> None:
        self.tray.showMessage("A.R.C.", text, self.tray.icon())

    def _on_heard(self, phrase: str) -> None:
        if self.active and self._listening and phrase == "clip":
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
