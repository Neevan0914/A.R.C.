"""The slider from perfect butler to merciless, with an example of each."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from config.settings import SARCASM_LEVELS
from core.assistant import sample
from interface.routine_editor import hint


class _Slider(QSlider):
    def wheelEvent(self, event) -> None:
        event.ignore()  # Scrolls the settings, instead of changing the level on the way.


class SarcasmSlider(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.slider = _Slider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, len(SARCASM_LEVELS) - 1)
        self.slider.setPageStep(1)
        self.slider.setAccessibleName("Sarcasm")
        self.setFocusProxy(self.slider)
        self.level_name = QLabel(objectName="sliderValue")
        self.example = hint("")
        title = QLabel("Sarcasm")
        title.setBuddy(self.slider)

        top = QHBoxLayout()
        top.addWidget(title)
        top.addStretch()
        top.addWidget(self.level_name)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        column.addLayout(top)
        column.addWidget(self.slider)
        column.addWidget(self.example)
        self.slider.valueChanged.connect(self._show_level)
        self._show_level(self.slider.value())

    def _show_level(self, level: int) -> None:
        self.level_name.setText(SARCASM_LEVELS[level])
        self.slider.setAccessibleDescription(SARCASM_LEVELS[level])
        self.example.setText(f"“{sample(level)}”")

    def level(self) -> int:
        return self.slider.value()

    def set_level(self, level: int) -> None:
        self.slider.setValue(level)
