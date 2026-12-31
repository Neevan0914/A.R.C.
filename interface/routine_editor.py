"""The page in Settings where a routine is made or changed."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from computer.web import clean_url
from config.settings import Routine
from core.routines import name_problem
from core.tools import ToolError
from interface.app_checks import AppChecks

_PLAYERS = (
    "spotify", "apple music", "youtube music", "amazon music", "deezer", "tidal", "itunes",
    "media player", "vlc",
)


def hint(text: str) -> QLabel:
    label = QLabel(text, objectName="muted")
    label.setWordWrap(True)
    return label


def app_picker() -> QComboBox:
    box = QComboBox()
    # A long app name must not make the panel wider.
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    return box


class ItemList(QWidget):
    """What was added so far, each with a button to remove it."""

    def __init__(self) -> None:
        super().__init__()
        self.items: list[str] = []
        self._rows = QVBoxLayout(self)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(4)
        self.hide()

    def set_items(self, items: list[str]) -> None:
        self.items = list(items)
        while self._rows.count():
            row = self._rows.takeAt(0).widget()
            row.hide()
            row.deleteLater()
        for item in self.items:
            self._rows.addWidget(self._row(item))
        self.setVisible(bool(self.items))

    def add(self, item: str) -> None:
        if item not in self.items:
            self.set_items([*self.items, item])

    def _row(self, item: str) -> QWidget:
        row = QWidget()
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        shown = item.removeprefix("https://")
        label.setText(label.fontMetrics().elidedText(shown, Qt.TextElideMode.ElideRight, 165))
        label.setMinimumWidth(1)  # so that a long name never makes the panel wider
        label.setToolTip(item.replace("<", "&lt;"))
        remove = QPushButton("Remove", objectName="small")
        remove.setAccessibleName(f"Remove {item}")
        remove.clicked.connect(lambda: self.set_items([i for i in self.items if i != item]))
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(label, 1)
        line.addWidget(remove)
        return row


class RoutineEditor(QWidget):
    done = Signal(object)  # Routine
    deleted = Signal()
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._others: list[Routine] = []
        self._games: list[str] = []
        self._start_menu: list[str] = []

        self.title = QLabel("", objectName="panelTitle")
        self.name = QLineEdit(maxLength=40)
        self.name.setPlaceholderText("Homework mode")
        self.app_choice = app_picker()
        self.apps = ItemList()
        self.site = QLineEdit(maxLength=500)
        self.site.setPlaceholderText("docs.google.com")
        self.add_site = QPushButton("Add")
        self.sites = ItemList()
        self.music = app_picker()
        self.closes = AppChecks()
        self.error = QLabel("", objectName="errorText")
        self.error.setWordWrap(True)
        self.error.setContentsMargins(22, 0, 22, 0)
        self.delete_button = QPushButton("Delete routine")
        self.save_button = QPushButton("Save routine", objectName="primary")
        self.cancel_button = QPushButton("Cancel")

        fields = QWidget(objectName="messageList")
        form = QVBoxLayout(fields)
        form.setContentsMargins(22, 0, 22, 8)
        form.setSpacing(6)
        form.addWidget(self.title)
        self._label(form, "Name", self.name)
        self.name_hint = hint("")
        form.addWidget(self.name_hint)
        self._label(form, "Opens these apps", self.app_choice)
        form.addWidget(self.apps)
        self._label(form, "Opens these websites", self.site, self.add_site)
        form.addWidget(self.sites)
        self._label(form, "Plays music from", self.music)
        form.addWidget(hint(
            "Opens the app and presses play, so it continues what you played last. For one "
            "playlist or video, add its link as a website instead."
        ))
        form.addSpacing(12)
        form.addWidget(QLabel("Closes these apps"))
        form.addWidget(self.closes)
        form.addSpacing(16)
        form.addWidget(self.delete_button)
        form.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(fields)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(22, 8, 22, 0)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 20, 0, 20)
        column.addWidget(scroll, 1)
        column.addWidget(self.error)
        column.addLayout(buttons)

        self.name.textChanged.connect(self._show_phrase)
        self.app_choice.activated.connect(self._add_app)
        self.add_site.clicked.connect(self._add_site)
        self.site.returnPressed.connect(self._add_site)
        self.save_button.clicked.connect(self._save)
        self.cancel_button.clicked.connect(self.cancelled)
        self.delete_button.clicked.connect(self._delete)

    @staticmethod
    def _label(form: QVBoxLayout, text: str, *widgets: QWidget) -> None:
        label = QLabel(text)
        label.setBuddy(widgets[0])
        widgets[0].setAccessibleName(text)
        form.addSpacing(12)
        form.addWidget(label)
        row = QHBoxLayout()
        row.addWidget(widgets[0], 1)
        for widget in widgets[1:]:
            row.addWidget(widget)
        form.addLayout(row)

    def open(self, routine: Routine | None, others: list[Routine]) -> None:
        """Edit `routine`, or make a new one. `others` are the ones it must differ from."""
        self._others = others
        self.title.setText("Change routine" if routine else "New routine")
        self.delete_button.setVisible(routine is not None)
        self._confirm_delete(False)
        routine = routine or Routine("")
        self.name.setText(routine.name)
        self._show_phrase()
        self.apps.set_items(routine.apps)
        self.site.clear()
        self.sites.set_items(routine.sites)
        self._fill_music(routine.music)
        self._fill_apps()
        self.closes.fill(routine.close, [])
        self.show_error("")
        self.name.setFocus()

    def set_choices(self, games: list[str], apps: list[str], programs: list[str]) -> None:
        """What was found on the computer. Keeps what is chosen now."""
        self._games, self._start_menu = games, apps
        self._fill_apps()
        self._fill_music(self.music.currentData() or "")
        self.closes.fill(self.closes.chosen(), programs)

    def _fill_apps(self) -> None:
        self.app_choice.clear()
        self.app_choice.addItem("Choose an app to add", "")
        for group in (self._start_menu, self._games):
            if group:
                self.app_choice.insertSeparator(self.app_choice.count())
            for name in group:
                self.app_choice.addItem(name, name)

    def _fill_music(self, selected: str) -> None:
        def is_player(name: str) -> bool:
            return any(player in name.casefold() for player in _PLAYERS)

        players = [a for a in self._start_menu if is_player(a)]
        others = [a for a in self._start_menu if not is_player(a)]
        self.music.clear()
        self.music.addItem("No music", "")
        missing = [selected] if selected not in [*self._start_menu, ""] else []
        for group in (missing, players, others):
            if group:
                self.music.insertSeparator(self.music.count())
            for name in group:
                self.music.addItem(name, name)
        self.music.setCurrentIndex(self.music.findData(selected))

    def _show_phrase(self) -> None:
        name = self.name.text().strip() or "homework mode"
        self.name_hint.setText(f"Say or type “Arc, {name}” to start it.".replace("<", "&lt;"))

    def _add_app(self) -> None:
        if name := self.app_choice.currentData():
            self.apps.add(name)
        self.app_choice.setCurrentIndex(0)

    def _add_site(self) -> bool:
        text = self.site.text().strip()
        if not text:
            return True
        try:
            self.sites.add(clean_url(text))
        except ToolError as exc:
            self.show_error(str(exc))
            self.site.setFocus()
            return False
        self.site.clear()
        self.show_error("")
        return True

    def _save(self) -> None:
        name = " ".join(self.name.text().split())
        if problem := name_problem(name, self._others):
            self.show_error(problem)
            self.name.setFocus()
            return
        if not self._add_site():  # one that was typed but not added yet
            return
        routine = Routine(
            name, self.apps.items, self.sites.items, self.music.currentData() or "",
            self.closes.chosen(),
        )
        if not (routine.apps or routine.sites or routine.music or routine.close):
            self.show_error("Choose at least one thing for it to do.")
            return
        self.done.emit(routine)

    def _delete(self) -> None:
        if self._deleting:
            self.deleted.emit()
        else:
            self._confirm_delete(True)

    def _confirm_delete(self, asking: bool) -> None:
        self._deleting = asking
        self.delete_button.setText("Click again to delete it" if asking else "Delete routine")

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))
