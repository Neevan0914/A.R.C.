"""Guides the user while A.R.C. learns how they say "Arc"."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from interface.theme import CYAN
from voice.taught import TAKES


class Dots(QWidget):
    """One dot for each take, filled once it is good."""

    SIZE, GAP = 12, 10

    def __init__(self) -> None:
        super().__init__()
        self.count = 0
        self.setFixedSize(QSize(TAKES * (self.SIZE + self.GAP), self.SIZE + 4))

    def set_count(self, count: int) -> None:
        self.count = count
        self.setAccessibleName(f"{count} of {TAKES}")
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i in range(TAKES):
            good = i < self.count
            painter.setPen(QPen(QColor(CYAN if good else "#3a5074"), 1.5))
            painter.setBrush(QColor(CYAN) if good else Qt.BrushStyle.NoBrush)
            painter.drawEllipse(
                QRectF(1 + i * (self.SIZE + self.GAP), 2, self.SIZE - 2, self.SIZE - 2)
            )


class TeachCard(QFrame):
    again = Signal()
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__(objectName="panel")
        self._learning = False
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.dots = Dots()
        self.again_button = QPushButton("Try again")
        self.close_button = QPushButton()
        self.again_button.clicked.connect(self.again)
        self.close_button.clicked.connect(self._close)
        row = QHBoxLayout()
        row.addWidget(self.dots)
        row.addStretch()
        row.addWidget(self.again_button)
        row.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(QLabel("How you say “Arc”", objectName="panelTitle"))
        layout.addWidget(self.text)
        layout.addLayout(row)
        self.hide()

    def start(self) -> None:
        self._learning = True
        self.dots.set_count(0)
        self.text.setText(f"Say “Arc” the way you normally do, {TAKES} times. Pause after each.")
        self.again_button.hide()
        self.close_button.setText("Cancel")
        self.show()

    def set_progress(self, count: int, problem: str) -> None:
        if not self._learning:
            return
        self.dots.set_count(count)
        left = TAKES - count
        self.text.setText(problem or ("Good. Once more." if left == 1 else f"Good. {left} more."))

    def finish(self, error: str) -> None:
        self._learning = False
        self.text.setText(error or "Got it. I'll listen for your “Arc” from now on.")
        self.again_button.setVisible(bool(error))
        self.close_button.setText("Close" if error else "Done")

    def stop(self) -> None:
        """Hide it when the lesson was cut short. A result stays until it is closed."""
        if self._learning:
            self._learning = False
            self.hide()

    def _close(self) -> None:
        if self._learning:
            self.cancelled.emit()
        else:
            self.hide()
