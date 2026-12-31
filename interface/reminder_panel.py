"""The reminders and timers that are waiting, with the time that is left."""

from __future__ import annotations

import math
import time
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core.reminders import Reminder
from core.when import clock

MAX_ROWS = 3  # The rest is counted. "What reminders do I have?" lists them all.



def time_left(reminder: Reminder, now: float) -> str:
    left = max(0, math.ceil(reminder.due - now))
    if left < 3600:
        return f"{left // 60}:{left % 60:02}"
    due = datetime.fromtimestamp(reminder.due)
    days = (due.date() - datetime.fromtimestamp(now).date()).days
    if days == 0:
        return clock(reminder.due)
    return f"{due:%a} {clock(reminder.due)}" if days < 7 else f"{due:%b} {due.day}"


class Title(QLabel):
    """One line that ends in "…" when it doesn't fit."""

    def __init__(self) -> None:
        super().__init__(objectName="historyTitle")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumWidth(1)
        self._whole = ""

    def show_text(self, text: str) -> None:
        self._whole = text
        self.setToolTip(text)
        self._fit()

    def _fit(self) -> None:
        self.setText(self.fontMetrics().elidedText(
            self._whole, Qt.TextElideMode.ElideRight, self.width()
        ))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()


class Row(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.reminder: Reminder | None = None
        self.title = Title()
        self.left = QLabel(objectName="countdown")
        self.cancel = QPushButton("×", objectName="cancelReminder")
        self.cancel.setFixedSize(24, 24)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.title, 1)
        layout.addWidget(self.left)
        layout.addWidget(self.cancel)

    def show_reminder(self, reminder: Reminder, now: float) -> None:
        if reminder != self.reminder:
            self.reminder = reminder
            self.title.show_text(reminder.title)
            self.cancel.setToolTip("Cancel it")
            self.cancel.setAccessibleName(f"Cancel {reminder.title}")
        self.left.setText(time_left(reminder, now))


class ReminderPanel(QFrame):
    """Only there while something is waiting."""

    cancelled = Signal(int)  # the reminder's id

    def __init__(self) -> None:
        super().__init__(objectName="panel")
        self.setFixedWidth(236)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 12, 14)
        layout.setSpacing(8)
        layout.addWidget(QLabel("Reminders", objectName="panelTitle"))
        self.rows = [Row() for _ in range(MAX_ROWS)]
        for row in self.rows:
            row.cancel.clicked.connect(
                lambda _=False, row=row: self.cancelled.emit(row.reminder.id)
            )
            layout.addWidget(row)
        self.more = QLabel(objectName="historyDetail")
        layout.addWidget(self.more)
        self.hide()

    def show_reminders(self, waiting: list[Reminder], rows: int = MAX_ROWS) -> None:
        now = time.time()
        count = min(len(waiting), rows)
        for index, row in enumerate(self.rows):
            row.setVisible(index < count)
            if index < count:
                row.show_reminder(waiting[index], now)
        rest = len(waiting) - count
        self.more.setText(f"and {rest} more")
        self.more.setVisible(rest > 0)
        self.setVisible(bool(waiting))
