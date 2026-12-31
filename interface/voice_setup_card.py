"""Offers the one-time download of the speech models, and shows its progress."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from interface.system_panel import Bar


class VoiceSetupCard(QFrame):
    download_requested = Signal()
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__(objectName="panel")
        self._downloading = False
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.bar = Bar()
        self.cancel_button = QPushButton("Not now")
        self.download_button = QPushButton("Download", objectName="primary")
        self.cancel_button.clicked.connect(self._cancel)
        self.download_button.clicked.connect(self._start)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.cancel_button)
        row.addWidget(self.download_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(QLabel("Set up voice", objectName="panelTitle"))
        layout.addWidget(self.text)
        layout.addWidget(self.bar)
        layout.addLayout(row)
        self.hide()

    def offer(self, size: int) -> None:
        if self._downloading:
            return
        self.text.setText(
            f"A.R.C. needs to download speech models once ({size / 1e6:,.0f} MB). They run on "
            "this computer, so what you say never leaves it."
        )
        self.bar.hide()
        self.download_button.show()
        self.cancel_button.setText("Not now")
        self.show()

    def set_progress(self, fraction: float) -> None:
        self.text.setText(f"Downloading speech models: {fraction * 100:.0f}%")
        self.bar.set_value(fraction * 100)

    def finish(self) -> None:
        self._downloading = False
        self.hide()

    def _start(self) -> None:
        self._downloading = True
        self.set_progress(0)
        self.bar.show()
        self.download_button.hide()
        self.cancel_button.setText("Cancel download")
        self.download_requested.emit()

    def _cancel(self) -> None:
        if self._downloading:
            self.cancelled.emit()
        else:
            self.hide()
