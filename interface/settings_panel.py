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
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config.settings import CONTEXT_SIZES, MAX_ROUTINES, Routine, Settings, normalize_host
from core.memories import Memory
from core.playtime import Playtime
from interface.app_checks import AppChecks
from interface.memory_page import MemoryPage
from interface.routine_editor import RoutineEditor, app_picker, hint
from interface.sarcasm_slider import SarcasmSlider
from interface.stats_page import StatsPage

PANEL_WIDTH = 320


class SettingsPanel(QFrame):
    saved = Signal(object)  # Settings
    routines_changed = Signal(list)  # saved at once, apart from the other settings
    memories_deleted = Signal(list)  # their ids; this happens at once too
    stats_opened = Signal()
    playtime_deleted = Signal(list)  # names of games; at once too
    teach_requested = Signal()
    forget_requested = Signal()

    def __init__(self) -> None:
        super().__init__(objectName="settingsPanel")
        self._open = False
        self._installed: list[str] = []
        self.setMaximumWidth(0)

        self.model = QComboBox()
        self.host = QLineEdit()
        self.user_name = QLineEdit(maxLength=60)
        self.user_name.setPlaceholderText("Optional")
        self.place = QLineEdit(maxLength=100)
        self.place.setPlaceholderText("Such as Portland, Maine")
        self.sarcasm = SarcasmSlider()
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
        self.teach_button = QPushButton()
        self.teach_button.clicked.connect(self.teach_requested)
        self.forget_button = QPushButton("Forget it")
        self.forget_button.clicked.connect(self.forget_requested)
        self.set_taught(False)
        self.clip_when_closed = QCheckBox("Listen for clips when I close A.R.C.")
        self.count_playtime = QComboBox()
        for value, name in (
            ("open", "While A.R.C. is running"), ("always", "Also when I close A.R.C."),
            ("off", "Never"),
        ):
            self.count_playtime.addItem(name, value)
        self.stats_button = QPushButton("See my gaming stats")
        self.stats_button.clicked.connect(self._show_stats)
        self.game = app_picker()
        self.closes = AppChecks()
        self.routines: list[Routine] = []
        self.routine_buttons: list[QPushButton] = []
        self._routine_list = QVBoxLayout()
        self._routine_list.setSpacing(6)
        self.new_routine = QPushButton("New routine")
        self.new_routine.clicked.connect(lambda: self._edit_routine(None))
        self._editing: int | None = None
        self.error = QLabel("", objectName="errorText")
        self.error.setWordWrap(True)
        self.error.hide()

        # The content keeps its width while the panel slides, so it never reflows.
        content = QWidget()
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
            form, "Your town", self.place,
            "For the weather when you say “Arc, good morning”. It is sent to open-meteo.com "
            "to look that up. Leave it empty to stay offline.",
        )
        form.addSpacing(12)
        form.addWidget(self.sarcasm)
        form.addSpacing(16)
        form.addWidget(QLabel("What A.R.C. remembers"))
        form.addWidget(hint(
            "Say or type “Arc, remember my bike is in the garage”. It still knows next week."
        ))
        self.memory_button = QPushButton()
        self.memory_button.clicked.connect(self._show_memories)
        form.addWidget(self.memory_button)
        self._field(
            form, "Conversation memory", self.context,
            "How much of the current chat it takes into account. Larger sizes use more "
            "graphics memory.",
        )
        form.addSpacing(16)
        form.addWidget(self.thinking)
        form.addWidget(hint("Better on hard questions, but slower."))
        self._field(
            form, "Speak replies aloud", self.speak,
            "Reminders are spoken too, unless you pick Never. Then you only hear a chime.",
        )
        form.addSpacing(16)
        form.addWidget(self.always_listen)
        form.addWidget(hint(
            "Keeps the microphone on. Speech is only processed on this computer, and "
            "anything that doesn't start with “Arc” is ignored."
        ))
        form.addSpacing(16)
        form.addWidget(QLabel("How you say “Arc”"))
        form.addWidget(hint(
            "If A.R.C. often misses it, say it five times and it learns your way. Your "
            "recordings aren't kept, only the pattern of the sound."
        ))
        teach_row = QHBoxLayout()
        teach_row.addWidget(self.teach_button, 1)
        teach_row.addWidget(self.forget_button)
        form.addLayout(teach_row)
        form.addSpacing(16)
        form.addWidget(self.clip_when_closed)
        form.addWidget(hint(
            "For games. Closing the window frees the AI's memory and keeps only a small "
            "listener on, for “Arc, clip that”. The clip comes from NVIDIA Instant Replay, "
            "so turn that on too (Alt+Z). To quit, use the icon next to the clock."
        ))
        form.addSpacing(16)
        form.addWidget(QLabel("Routines"))
        form.addWidget(hint(
            "Your own commands, such as “Arc, homework mode”. Each opens and closes what you "
            "choose."
        ))
        form.addLayout(self._routine_list)
        form.addWidget(self.new_routine)
        self._field(
            form, "Game mode opens", self.game,
            "Say or type “Arc, game time”. It also unloads the AI to free memory. "
            "“Arc, game over” ends it.",
        )
        form.addSpacing(10)
        form.addWidget(QLabel("Game mode closes"))
        form.addWidget(self.closes)
        self._field(
            form, "Count how long I play", self.count_playtime,
            "Ask “Arc, how long have I played today?”. If it also counts when closed, A.R.C. "
            "stays next to the clock with the microphone off, and uses little memory.",
        )
        form.addWidget(self.stats_button)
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
        self.editor = RoutineEditor()
        self.editor.done.connect(self._routine_done)
        self.editor.deleted.connect(lambda: self._routine_done(None))
        self.editor.cancelled.connect(self._leave_editor)
        self.pages = QStackedWidget()
        self.pages.setFixedWidth(PANEL_WIDTH - 1)
        self.pages.addWidget(content)
        self.pages.addWidget(self.editor)
        self.memory_page = MemoryPage()
        self.memory_page.closed.connect(self._leave_memories)
        self.memory_page.deleted.connect(self.memories_deleted)
        self.pages.addWidget(self.memory_page)
        self.stats_page = StatsPage()
        self.stats_page.closed.connect(self._leave_stats)
        self.stats_page.deleted.connect(self.playtime_deleted)
        self.pages.addWidget(self.stats_page)
        outer.addWidget(self.pages, alignment=Qt.AlignmentFlag.AlignLeft)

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
        self.place.setText(settings.place)
        self.sarcasm.set_level(settings.sarcasm)
        self.context.setCurrentIndex(self.context.findData(settings.context_size))
        self.thinking.setChecked(settings.thinking)
        self.speak.setCurrentIndex(self.speak.findData(settings.speak_replies))
        self.always_listen.setChecked(settings.always_listen)
        self.clip_when_closed.setChecked(settings.clip_when_closed)
        self.count_playtime.setCurrentIndex(
            self.count_playtime.findData(settings.count_playtime)
        )
        self._fill_games(settings.game, [], [])
        self.closes.fill(settings.game_close, [])
        self.set_routines(settings.routines)
        self.pages.setCurrentIndex(0)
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
            self.closes.fill(self.closes.chosen(), programs)
            self.editor.set_choices(games, apps, programs)

    def _fill_games(self, selected: str, games: list[str], apps: list[str]) -> None:
        self.game.clear()
        self.game.addItem("No game", "")
        for group in ([selected] if selected not in games + apps + [""] else [], games, apps):
            if group:
                self.game.insertSeparator(self.game.count())
            for name in group:
                self.game.addItem(name, name)
        self.game.setCurrentIndex(self.game.findData(selected))

    def set_taught(self, taught: bool) -> None:
        self.teach_button.setText("Teach it again" if taught else "Teach A.R.C. my “Arc”")
        self.forget_button.setVisible(taught)

    # Memories

    def set_memories(self, memories: list[Memory]) -> None:
        self.memory_button.setText(f"See and delete ({len(memories)})" if memories else "Nothing yet")
        self.memory_button.setEnabled(bool(memories) or self.pages.currentIndex() == 2)
        self.memory_page.set_memories(memories)

    def _show_memories(self) -> None:
        self.memory_page.open()
        self.pages.setCurrentIndex(2)

    def _leave_memories(self) -> None:
        self.pages.setCurrentIndex(0)
        self.memory_button.setEnabled(bool(self.memory_page.rows))
        self.memory_button.setFocus()

    # Gaming stats

    def set_playtime(self, playtime: Playtime) -> None:
        self.stats_page.show_playtime(playtime)

    def _show_stats(self) -> None:
        self.stats_opened.emit()  # to show the latest numbers
        self.stats_page.open()
        self.pages.setCurrentWidget(self.stats_page)

    def _leave_stats(self) -> None:
        self.pages.setCurrentIndex(0)
        self.stats_button.setFocus()

    # Routines

    def set_routines(self, routines: list[Routine]) -> None:
        self.routines = list(routines)
        for button in self.routine_buttons:
            self._routine_list.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.routine_buttons = []
        self.new_routine.setEnabled(len(self.routines) < MAX_ROUTINES)
        for index, routine in enumerate(self.routines):
            button = QPushButton(routine.name.replace("&", "&&"), objectName="listItem")
            button.setToolTip("Change this routine")
            button.clicked.connect(lambda _=False, i=index: self._edit_routine(i))
            self.routine_buttons.append(button)
            self._routine_list.addWidget(button)

    def _edit_routine(self, index: int | None) -> None:
        self._editing = index
        others = [r for i, r in enumerate(self.routines) if i != index]
        self.editor.open(None if index is None else self.routines[index], others)
        self.pages.setCurrentIndex(1)

    def _routine_done(self, routine: Routine | None) -> None:
        """Save what was edited, or delete it when there is None."""
        routines = list(self.routines)
        at = len(routines) if self._editing is None else self._editing
        routines[at:at + 1] = [routine] if routine else []
        self.routines_changed.emit(routines)

    def routines_saved(self, routines: list[Routine]) -> None:
        self.set_routines(routines)
        self._leave_editor()

    def _leave_editor(self) -> None:
        self.pages.setCurrentIndex(0)
        self.new_routine.setFocus()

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
                place=self.place.text().strip(),
                sarcasm=self.sarcasm.level(),
                context_size=self.context.currentData(),
                thinking=self.thinking.isChecked(),
                always_listen=self.always_listen.isChecked(),
                speak_replies=self.speak.currentData(),
                clip_when_closed=self.clip_when_closed.isChecked(),
                count_playtime=self.count_playtime.currentData(),
                game=self.game.currentData() or "",
                game_close=self.closes.chosen(),
                routines=self.routines,
            )
        )

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _field(self, form: QVBoxLayout, name: str, widget: QWidget, note: str = "") -> None:
        label = QLabel(name)
        label.setBuddy(widget)
        widget.setAccessibleName(name)
        form.addSpacing(12)
        form.addWidget(label)
        form.addWidget(widget)
        if note:
            form.addWidget(hint(note))
