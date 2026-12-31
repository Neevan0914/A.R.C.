"""The command history: every action A.R.C. took, or tried to take."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from core.tools import ToolEvent, ToolStatus
from interface import theme

MAX_ENTRIES = 100
_COLORS = {
    ToolStatus.RUNNING: theme.BLUE,
    ToolStatus.CONFIRMING: theme.AMBER,
    ToolStatus.DONE: theme.CYAN,
    ToolStatus.FAILED: theme.RED,
    ToolStatus.CANCELLED: theme.MUTED,
}


def _label(name: str) -> QLabel:
    label = QLabel(objectName=name)
    label.setTextFormat(Qt.TextFormat.PlainText)  # Titles can hold any text.
    label.setWordWrap(True)
    return label


class HistoryEntry(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.title = _label("historyTitle")
        self.status = _label("historyDetail")
        self.detail = _label("historyDetail")
        time = QLabel(datetime.now().strftime("%H:%M"), objectName="historyDetail")
        top = QHBoxLayout()
        top.addWidget(self.status, 1)
        top.addWidget(time)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.title)
        layout.addLayout(top)
        layout.addWidget(self.detail)

    def show_event(self, event: ToolEvent) -> None:
        self.title.setText(event.title)
        self.status.setText(event.status.value)
        self.status.setStyleSheet(f"color: {_COLORS[event.status]};")
        self.detail.setText(event.detail)
        # When an action worked, its title already says what happened.
        self.detail.setVisible(event.status in (ToolStatus.FAILED, ToolStatus.CANCELLED))


class HistoryPanel(QFrame):
    def __init__(self) -> None:
        super().__init__(objectName="panel")
        self.setFixedWidth(236)
        self.entries: dict[int, HistoryEntry] = {}
        self._empty = _label("muted")
        self._empty.setText("Actions on your computer will be listed here.")

        content = QWidget(objectName="messageList")
        self._list = QVBoxLayout(content)
        self._list.setContentsMargins(0, 0, 8, 0)
        self._list.setSpacing(14)
        self._list.addWidget(self._empty)
        self._list.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 8, 14)
        layout.setSpacing(12)
        layout.addWidget(QLabel("Command history", objectName="panelTitle"))
        layout.addWidget(scroll, 1)

    def record(self, event: ToolEvent) -> None:
        """Add an action, or update it when its status changes. Newest first."""
        if event.id not in self.entries:
            self._empty.hide()
            self.entries[event.id] = HistoryEntry()
            self._list.insertWidget(0, self.entries[event.id])
            if len(self.entries) > MAX_ENTRIES:
                oldest = self.entries.pop(min(self.entries))
                self._list.removeWidget(oldest)
                oldest.deleteLater()
        self.entries[event.id].show_event(event)
