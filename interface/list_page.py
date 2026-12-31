"""A page in Settings with a list of things that can be deleted, one by one or all."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from core.tools import CONFIRMATIONS
from interface.routine_editor import hint


def breakable(text: str) -> str:
    """Lets a long word, such as a link, continue on the next line."""
    return " ".join(
        "\u200b".join(word[i:i + 12] for i in range(0, len(word), 12)) if len(word) > 24 else word
        for word in text.split(" ")
    )


class ListRow(QFrame):
    deleted = Signal(object)  # the key

    def __init__(self, key: object, text: str, detail: str) -> None:
        super().__init__(objectName="listRow")
        self.key = key
        self._sure = False
        self.text = self._label(text)
        self.detail = self._label(detail)
        self.detail.setObjectName("historyDetail")
        self.delete_button = QPushButton("Delete", objectName="small")
        self.delete_button.setAccessibleName(f"Delete {text}")
        self.delete_button.clicked.connect(self._delete)
        below = QHBoxLayout()
        below.addWidget(self.detail, 1)
        below.addWidget(self.delete_button, alignment=Qt.AlignmentFlag.AlignBottom)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self.text)
        layout.addLayout(below)

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(breakable(text))
        label.setWordWrap(True)
        label.setMinimumWidth(1)
        return label

    def _delete(self) -> None:
        if self._sure:
            self.deleted.emit(self.key)
        else:
            self._sure = True
            self.delete_button.setText("Click again to delete")


class ListPage(QWidget):
    closed = Signal()
    deleted = Signal(list)  # keys

    def __init__(self, title: str, note: str, empty: str, above: QWidget | None = None) -> None:
        """`above` is shown between the note and the list."""
        super().__init__()
        self.rows: list[ListRow] = []
        self._clicks = 0  # on "Delete everything"
        self.empty = hint(empty)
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
        column.addWidget(QLabel(title, objectName="panelTitle"))
        column.addWidget(hint(note))
        column.addSpacing(4)
        if above:
            column.addWidget(above)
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
        """Start afresh: what was half confirmed before has to be confirmed again."""
        self._show_clicks(0)
        for row in self.rows:
            row._sure = False
            row.delete_button.setText("Delete")
        self.show_error("")
        self.back.setFocus()

    def set_rows(self, rows: list[ListRow]) -> None:
        """A changed list has to be confirmed again."""
        self._show_clicks(0)
        for row in self.rows:
            self._list.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows = rows
        for row in rows:
            row.deleted.connect(lambda key: self.deleted.emit([key]))
            self._list.addWidget(row)
        self.empty.setVisible(not rows)
        self.delete_all.setVisible(bool(rows))

    def _delete_all(self) -> None:
        self._show_clicks(self._clicks + 1)
        if self._clicks == CONFIRMATIONS:
            self.deleted.emit([row.key for row in self.rows])

    def _show_clicks(self, clicks: int) -> None:
        self._clicks = clicks
        left = CONFIRMATIONS - clicks
        self.delete_all.setText(
            "Delete everything" if not clicks else f"Click {left} more time{'s' * (left > 1)}"
        )

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))
