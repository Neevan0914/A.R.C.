"""A list of apps to tick, for what game mode or a routine closes."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QVBoxLayout, QWidget

from core.app_closer import app_label


class AppChecks(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.boxes: dict[str, QCheckBox] = {}
        self._list = QVBoxLayout()
        self._list.setSpacing(8)
        self._hint = QLabel("", objectName="muted")
        self._hint.setWordWrap(True)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        column.addLayout(self._list)
        column.addWidget(self._hint)

    def chosen(self) -> list[str]:
        return [program for program, box in self.boxes.items() if box.isChecked()]

    def fill(self, chosen: list[str], programs: list[str]) -> None:
        """Show the chosen programs and those that are open now."""
        for box in self.boxes.values():
            self._list.removeWidget(box)
            box.hide()
            box.deleteLater()
        self.boxes = {}
        for program in sorted({*chosen, *programs}, key=lambda p: app_label(p).casefold()):
            box = QCheckBox(self)
            box.ensurePolished()  # so the name is measured in the font it is shown in
            # Shortened, so that a long name never makes the panel wider.
            name = box.fontMetrics().elidedText(
                app_label(program), Qt.TextElideMode.ElideRight, 200
            )
            box.setText(name.replace("&", "&&"))
            box.setToolTip(program)
            box.setChecked(program in chosen)
            self.boxes[program] = box
            self._list.addWidget(box)
        self._hint.setText(
            "These are the apps that are open now. A.R.C. asks three times before it closes "
            "them." if self.boxes else "Open an app to see it here."
        )
