"""Slide-out settings panel."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from config.settings import CONTEXT_SIZES, Settings, normalize_host
from core.game_mode import app_label

PANEL_WIDTH = 320


class SettingsPanel(QFrame):
    saved = Signal(object)  # Settings

    def __init__(self) -> None:
        super().__init__(objectName="settingsPanel")
        self._open = False
        self._installed: list[str] = []
        self.setMaximumWidth(0)

        self.model = QComboBox()
        self.host = QLineEdit()
        self.user_name = QLineEdit(maxLength=60)
        self.user_name.setPlaceholderText("Optional")
        self.context = QComboBox()
        for size in CONTEXT_SIZES:
            self.context.addItem(f"{size:,} tokens", size)
        self.thinking = QCheckBox("Think before answering")
        self.speak = QComboBox()
        for value, name in (
            ("voice", "When I speak to A.R.C."), ("always", "Always"), ("never", "Never"),
        ):
            self.speak.addItem(name, value)
        self.always_listen = QCheckBox("Always listen for “Arc”")
        self.clip_when_closed = QCheckBox("Listen for clips when I close A.R.C.")
        self.game = QComboBox()
        self.game.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.close_boxes: dict[str, QCheckBox] = {}
        self._close_list = QVBoxLayout()
        self._close_list.setSpacing(8)
        self.close_hint = self._hint("")
        self.error = QLabel("", objectName="errorText")
        self.error.setWordWrap(True)
        self.error.hide()

        # The content keeps its width while the panel slides, so it never reflows.
        content = QWidget()
        content.setFixedWidth(PANEL_WIDTH - 1)
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 20, 0, 20)
        fields = QWidget(objectName="messageList")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(fields)
        column.addWidget(scroll, 1)
        form = QVBoxLayout(fields)
        form.setContentsMargins(22, 0, 22, 8)
        form.setSpacing(6)
        form.addWidget(QLabel("Settings", objectName="panelTitle"))
        self._field(form, "AI model", self.model)
        self._field(form, "Your name", self.user_name)
        self._field(
            form, "Conversation memory", self.context,
            "Larger sizes remember more but use more graphics memory.",
        )
        form.addSpacing(16)
        form.addWidget(self.thinking)
        form.addWidget(self._hint("Better on hard questions, but slower."))
        self._field(form, "Speak replies aloud", self.speak)
        form.addSpacing(16)
        form.addWidget(self.always_listen)
        form.addWidget(self._hint(
            "Keeps the microphone on. Speech is only processed on this computer, and "
            "anything that doesn't start with “Arc” is ignored."
        ))
        form.addSpacing(16)
        form.addWidget(self.clip_when_closed)
        form.addWidget(self._hint(
            "For games. Closing the window frees the AI's memory and keeps only a small "
            "listener on, for “Arc, clip that”. The clip comes from NVIDIA Instant Replay, "
            "so turn that on too (Alt+Z). To quit, use the icon next to the clock."
        ))
        self._field(
            form, "Game mode opens", self.game,
            "Say or type “Arc, game time”. It also unloads the AI to free memory. "
            "“Arc, game over” ends it.",
        )
        form.addSpacing(10)
        form.addWidget(QLabel("Game mode closes"))
        form.addLayout(self._close_list)
        form.addWidget(self.close_hint)
        self._field(form, "Ollama address", self.host)
        form.addSpacing(10)
        form.addWidget(self.error)
        form.addStretch()

        self.save_button = QPushButton("Save", objectName="primary")
        self.cancel_button = QPushButton("Cancel")
        self.save_button.clicked.connect(self._save)
        self.cancel_button.clicked.connect(self.close_panel)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(22, 8, 22, 0)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        column.addLayout(buttons)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(1, 0, 0, 0)
        outer.addWidget(content, alignment=Qt.AlignmentFlag.AlignLeft)

        self._slide = QPropertyAnimation(self, b"maximumWidth", self)
        self._slide.setDuration(200)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.finished.connect(self._after_slide)
        self.hide()

    @property
    def is_open(self) -> bool:
        return self._open

    def set_installed_models(self, names: list[str]) -> None:
        self._installed = names
        if self._open:
            self._fill_models(self.model.currentData())

    def open_panel(self, settings: Settings) -> None:
        self._fill_models(settings.model)
        self.host.setText(settings.host)
        self.user_name.setText(settings.user_name)
        self.context.setCurrentIndex(self.context.findData(settings.context_size))
        self.thinking.setChecked(settings.thinking)
        self.speak.setCurrentIndex(self.speak.findData(settings.speak_replies))
        self.always_listen.setChecked(settings.always_listen)
        self.clip_when_closed.setChecked(settings.clip_when_closed)
        self._fill_games(settings.game, [], [])
        self._fill_close(settings.game_close, [])
        self.error.hide()
        self._open = True
        self.show()
        self._animate_to(PANEL_WIDTH)
        self.model.setFocus()

    def close_panel(self) -> None:
        self._open = False
        self._animate_to(0)

    def _animate_to(self, width: int) -> None:
        self._slide.stop()
        self._slide.setStartValue(self.maximumWidth())
        self._slide.setEndValue(width)
        self._slide.start()

    def _after_slide(self) -> None:
        if not self._open:
            self.hide()  # Also takes the hidden fields out of the Tab order.

    def _fill_models(self, selected: str) -> None:
        self.model.clear()
        for name in self._installed:
            self.model.addItem(name, name)
        if selected not in self._installed:
            self.model.insertItem(0, f"{selected} (not installed)", selected)
        self.model.setCurrentIndex(self.model.findData(selected))

    def set_game_choices(self, games: list[str], apps: list[str], programs: list[str]) -> None:
        """Fill in what was found on the computer. Keeps what is chosen now."""
        if self._open:
            self._fill_games(self.game.currentData(), games, apps)
            self._fill_close(self._chosen_to_close(), programs)

    def _fill_games(self, selected: str, games: list[str], apps: list[str]) -> None:
        self.game.clear()
        self.game.addItem("No game", "")
        for group in ([selected] if selected not in games + apps + [""] else [], games, apps):
            if group:
                self.game.insertSeparator(self.game.count())
            for name in group:
                self.game.addItem(name, name)
        self.game.setCurrentIndex(self.game.findData(selected))

    def _fill_close(self, chosen: list[str], programs: list[str]) -> None:
        for box in self.close_boxes.values():
            self._close_list.removeWidget(box)
            box.hide()
            box.deleteLater()
        self.close_boxes = {}
        for program in sorted({*chosen, *programs}, key=lambda p: app_label(p).casefold()):
            box = QCheckBox(app_label(program).replace("&", "&&"))
            box.setToolTip(program)
            box.setChecked(program in chosen)
            self.close_boxes[program] = box
            self._close_list.addWidget(box)
        self.close_hint.setText(
            "These are the apps that are open now. A.R.C. asks three times before it closes "
            "them." if self.close_boxes else "Open an app to see it here."
        )

    def _chosen_to_close(self) -> list[str]:
        return [program for program, box in self.close_boxes.items() if box.isChecked()]

    def _save(self) -> None:
        try:
            host = normalize_host(self.host.text())
        except ValueError as exc:
            self.show_error(str(exc))
            self.host.setFocus()
            return
        self.saved.emit(
            Settings(
                model=self.model.currentData(),
                host=host,
                user_name=self.user_name.text().strip(),
                context_size=self.context.currentData(),
                thinking=self.thinking.isChecked(),
                always_listen=self.always_listen.isChecked(),
                speak_replies=self.speak.currentData(),
                clip_when_closed=self.clip_when_closed.isChecked(),
                game=self.game.currentData() or "",
                game_close=self._chosen_to_close(),
            )
        )

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _field(self, form: QVBoxLayout, name: str, widget: QWidget, hint: str = "") -> None:
        label = QLabel(name)
        label.setBuddy(widget)
        widget.setAccessibleName(name)
        form.addSpacing(12)
        form.addWidget(label)
        form.addWidget(widget)
        if hint:
            form.addWidget(self._hint(hint))

    @staticmethod
    def _hint(text: str) -> QLabel:
        label = QLabel(text, objectName="muted")
        label.setWordWrap(True)
        return label
