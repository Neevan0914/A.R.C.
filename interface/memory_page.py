"""The page in Settings with everything A.R.C. remembers."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from core.memories import Memory
from core.tools import CONFIRMATIONS
from interface.routine_editor import hint


def breakable(text: str) -> str:
    """Lets a long word, such as a link, continue on the next line."""
    return " ".join(
        "\u200b".join(word[i:i + 12] for i in range(0, len(word), 12)) if len(word) > 24 else word
        for word in text.split(" ")
    )


class MemoryRow(QFrame):
    deleted = Signal(int)  # the memory's id

    def __init__(self, memory: Memory) -> None:
        super().__init__(objectName="memoryRow")
        self.memory = memory
        self._sure = False
        self.text = QLabel()
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setText(breakable(memory.text))
        self.text.setWordWrap(True)
        self.text.setMinimumWidth(1)
        saved = datetime.fromtimestamp(memory.saved)
        date = QLabel(f"{saved:%B} {saved.day}, {saved.year}", objectName="historyDetail")
        self.delete_button = QPushButton("Delete", objectName="small")
        self.delete_button.setAccessibleName(f"Delete {memory.text}")
        self.delete_button.clicked.connect(self._delete)
        below = QHBoxLayout()
        below.addWidget(date, 1)
        below.addWidget(self.delete_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self.text)
        layout.addLayout(below)

    def _delete(self) -> None:
        if self._sure:
            self.deleted.emit(self.memory.id)
        else:
            self._sure = True
            self.delete_button.setText("Click again to delete")


class MemoryPage(QWidget):
    closed = Signal()
    deleted = Signal(list)  # ids

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[MemoryRow] = []
        self._clicks = 0  # on "Delete everything"
        self.empty = hint("Nothing yet. Say or type “Arc, remember my bike is in the garage”.")
        self.error = QLabel("", objectName="errorText")
        self.error.setWordWrap(True)
        self.error.setContentsMargins(22, 0, 22, 0)
        self.error.hide()
        self.delete_all = QPushButton()
        self.back = QPushButton("Back", objectName="primary")

        fields = QWidget(objectName="messageList")
        column = QVBoxLayout(fields)
        column.setContentsMargins(22, 0, 22, 8)
        column.setSpacing(8)
        column.addWidget(QLabel("What A.R.C. remembers", objectName="panelTitle"))
        column.addWidget(hint(
            "Only what you asked it to, newest first. It is kept in a plain file on this "
            "computer that anyone who uses it can open, so leave out important passwords."
        ))
        column.addSpacing(4)
        column.addWidget(self.empty)
        self._list = QVBoxLayout()
        self._list.setSpacing(8)
        column.addLayout(self._list)
        column.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(fields)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(22, 8, 22, 0)
        buttons.addWidget(self.delete_all)
        buttons.addWidget(self.back)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 20, 0, 20)
        outer.addWidget(scroll, 1)
        outer.addWidget(self.error)
        outer.addLayout(buttons)

        self.back.clicked.connect(self.closed)
        self.delete_all.clicked.connect(self._delete_all)
        self._show_clicks(0)

    def open(self) -> None:
        self.set_memories([row.memory for row in reversed(self.rows)])
        self.show_error("")
        self.back.setFocus()

    def set_memories(self, memories: list[Memory]) -> None:
        """Oldest first, as they are kept. A changed list has to be confirmed again."""
        self._show_clicks(0)
        for row in self.rows:
            self._list.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows = [MemoryRow(memory) for memory in reversed(memories)]
        for row in self.rows:
            row.deleted.connect(lambda memory_id: self.deleted.emit([memory_id]))
            self._list.addWidget(row)
        self.empty.setVisible(not self.rows)
        self.delete_all.setVisible(bool(self.rows))

    def _delete_all(self) -> None:
        self._show_clicks(self._clicks + 1)
        if self._clicks == CONFIRMATIONS:
            self.deleted.emit([row.memory.id for row in self.rows])

    def _show_clicks(self, clicks: int) -> None:
        self._clicks = clicks
        left = CONFIRMATIONS - clicks
        self.delete_all.setText(
            "Delete everything" if not clicks else f"Click {left} more time{'s' * (left > 1)}"
        )

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))
