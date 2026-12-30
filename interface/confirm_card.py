"""Asks the user to confirm a sensitive action, one step at a time."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from core.tools import CONFIRMATIONS, ConfirmRequest

# Long enough that a double-click cannot confirm two steps.
PAUSE_MS = 700


class ConfirmCard(QFrame):
    answered = Signal(object, bool)  # the ConfirmRequest, and whether it was confirmed

    def __init__(self) -> None:
        super().__init__(objectName="confirmCard")
        self._request: ConfirmRequest | None = None
        self.title = QLabel(objectName="confirmTitle")
        self.reason = QLabel()
        for label in (self.title, self.reason):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
        self.step = QLabel(objectName="muted")
        self.cancel_button = QPushButton("Cancel")
        self.confirm_button = QPushButton()
        self.cancel_button.clicked.connect(lambda: self._answer(False))
        self.confirm_button.clicked.connect(lambda: self._answer(True))

        row = QHBoxLayout()
        row.addWidget(self.step, 1)
        row.addWidget(self.cancel_button)
        row.addWidget(self.confirm_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 12, 12)
        layout.setSpacing(6)
        layout.addWidget(self.title)
        layout.addWidget(self.reason)
        layout.addSpacing(4)
        layout.addLayout(row)

        self._pause = QTimer(self)
        self._pause.setSingleShot(True)
        self._pause.setInterval(PAUSE_MS)
        self._pause.timeout.connect(lambda: self.confirm_button.setEnabled(True))
        self.hide()

    def ask(self, request: ConfirmRequest) -> None:
        self._request = request
        self.title.setText(f"{request.title}?")
        self.reason.setText(request.reason)
        self.step.setText(f"Confirmation {request.step} of {CONFIRMATIONS}")
        last = request.step == CONFIRMATIONS
        self.confirm_button.setText("Confirm and do it" if last else "Confirm")
        self.confirm_button.setEnabled(False)
        self._pause.start()
        self.show()
        self.cancel_button.setFocus()  # Enter must never confirm by accident.

    def _answer(self, confirmed: bool) -> None:
        request, self._request = self._request, None
        self.confirm_button.setEnabled(False)
        if request:
            self.answered.emit(request, confirmed)
