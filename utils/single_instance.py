"""Keeps a second start from opening a second A.R.C.: it shows the first instead."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


class SingleInstance(QObject):
    show_requested = Signal()

    def __init__(self, folder: Path) -> None:
        super().__init__()
        # The data folder is different for each Windows user.
        self._name = "arc-" + hashlib.sha256(str(folder).encode()).hexdigest()[:16]
        self._server: QLocalServer | None = None

    def is_first(self) -> bool:
        """True for the first A.R.C. Otherwise asks that one to show itself."""
        socket = QLocalSocket()
        socket.connectToServer(self._name)
        if socket.waitForConnected(500):
            if sys.platform == "win32":
                import ctypes

                # Lets the running A.R.C. come to the front.
                ctypes.windll.user32.AllowSetForegroundWindow(-1)
            socket.write(b"show")
            socket.waitForBytesWritten(500)
            socket.disconnectFromServer()
            return False
        QLocalServer.removeServer(self._name)  # left behind by a crash
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_connection)
        self._server.listen(self._name)
        return True

    def _on_connection(self) -> None:
        socket = self._server.nextPendingConnection()
        socket.disconnected.connect(socket.deleteLater)
        self.show_requested.emit()
