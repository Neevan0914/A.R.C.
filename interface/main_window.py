"""The main window: lays out the panels and tracks the assistant's state."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import replace

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from computer.clip_library import ClipLibrary, is_gallery_request
from computer.clips import is_clip_request
from computer.games import GameSpotter
from computer.music import MusicPlayer
from computer.screen import TakePicture
from computer.system_info import SystemMonitor
from computer.typist import Typist
from computer.weather import Weather
from config.settings import Routine, Settings, SettingsStore
from core import tone
from core.assistant import pick_model
from core.game_mode import GameMode
from core.gaming_stats import GamingStats, session_summary
from core.memories import Memories
from core.ollama_client import ChatChunk
from core.playtime import Playtime
from core.reminders import LATE, TIMER, Reminder, Reminders
from core.routines import Routines
from core.tools import ConfirmRequest, Tool, ToolError, ToolEvent, ToolStatus
from interface.bridge import AssistantBridge
from interface.clip_gallery import ClipGallery
from interface.confirm_card import ConfirmCard
from interface.conversation_panel import ConversationPanel
from interface.background import Background
from interface.dictation import Dictation
from interface.history_panel import HistoryPanel
from interface.icon import app_icon
from interface.reminder_panel import MAX_ROWS, ReminderPanel
from interface.settings_panel import SettingsPanel
from interface.status_ring import AIState, StatusRing
from interface.system_panel import SystemPanel
from interface.teach_card import TeachCard
from interface.voice_controller import MicState, VoiceController
from interface.voice_setup_card import VoiceSetupCard
from voice import clip_lines
from voice.dictation import Start, find_dictation

log = logging.getLogger(__name__)
CHECK_INTERVAL_MS = 10_000
LEAVE_MS = 20_000
DUE_INTERVAL_MS = 1000
ROOMY = 720  # below this height, the side panels are made smaller
LINGER_MS = 60_000  # after the last reminder, when only reminders kept A.R.C. running
MAX_READY = 5  # reminders that are spoken ahead of time when the window closes
_STOP_WORDS = re.compile(
    r"(?:please )?(?:stop(?: talking| it)?|be quiet|quiet|shut up|cancel|never ?mind)[.!]*",
    re.IGNORECASE,
)


def _literal(text: str) -> str:
    """Keeps the backslashes and underscores of a path from acting as Markdown."""
    return re.sub(r"([\\`*_{}\[\]<>()#+\-.!|~])", r"\\\1", text)


class SpareLabel(QLabel):
    """Disappears instead of being cut off when the window is narrow."""

    def __init__(self, text: str, name: str = "muted") -> None:
        super().__init__(text, objectName=name)
        self.setMinimumWidth(1)

    def paintEvent(self, event) -> None:
        if self.width() >= self.sizeHint().width():
            super().paintEvent(event)


class MainWindow(QMainWindow):
    def __init__(
        self, store: SettingsStore, tools: list[Tool], voice: VoiceController | None = None,
        background: Background | None = None,
        game: GameMode | None = None, routines: Routines | None = None,
        reminders: Reminders | None = None, weather: Weather | None = None,
        memories: Memories | None = None, camera: TakePicture | None = None,
        playtime: Playtime | None = None, library: ClipLibrary | None = None,
    ) -> None:
        super().__init__()
        self._store = store
        self.settings = store.load()
        tone.set_level(self.settings.sarcasm)
        self.game = game = game or GameMode()
        routines = routines or Routines(
            game.library, game.closer, MusicPlayer(game.library, game.desktop)
        )
        self.reminders = reminders or Reminders(store.path.with_name("reminders.json"))
        self.memories = memories or Memories(store.path.with_name("memories.json"))
        spotter = GameSpotter(game.desktop)
        self.playtime = playtime or Playtime(
            store.path.with_name("playtime.json"), lambda: spotter.look(self.settings.game)
        )
        game.summary = lambda since: session_summary(self.playtime, since)
        self._unspoken: list[tuple[Reminder, str]] = []  # due, but not said aloud yet
        self.bridge = AssistantBridge(
            self.settings, tools, game, routines, self.reminders, weather or Weather(),
            self.memories, camera, GamingStats(self.playtime),
        )
        self.gallery = ClipGallery(library or ClipLibrary(store.path.with_name("clips.json")))
        self.voice = voice or VoiceController()
        self.background = background or Background(app_icon())
        self.dictation = Dictation(Typist(game.desktop), self.bridge.new_action_id)
        self._typing_into = ""
        self._explained_typing = False
        self._clipping = False
        self._clip_line = ""  # the latest line, so it isn't repeated
        self._quitting = False
        self._leaving = False  # stepping aside for a game, once A.R.C. stops talking
        self._by_voice = False  # whether the message being sent was spoken
        self._speak_reply = False
        self._speaking = False
        self._teach_next = False  # after the speech models are downloaded
        self._installed: list[str] = []
        self._model: str | None = None  # the installed model in use
        self._request: int | None = None  # the reply being generated
        self._answered = False  # whether this reply has said or done anything

        self.setWindowTitle("A.R.C.")
        self.setMinimumSize(860, 600)
        self.resize(1180, 760)
        # Next to the settings file, so everything of A.R.C. is in one folder.
        self._layout = QSettings(
            str(store.path.with_name("window.ini")), QSettings.Format.IniFormat
        )
        if geometry := self._layout.value("geometry"):
            self.restoreGeometry(geometry)  # Qt keeps it on a screen that exists.
        self._build()
        self._connect()

        self._check_timer = QTimer(self)
        self._check_timer.setInterval(CHECK_INTERVAL_MS)
        self._check_timer.timeout.connect(self._check_connection)
        self._check_timer.start()
        self._check_connection()
        self._due_timer = QTimer(self, interval=DUE_INTERVAL_MS)
        self._due_timer.timeout.connect(self._check_reminders)
        self._due_timer.start()
        self._linger = QTimer(self, singleShot=True, interval=LINGER_MS)
        self._linger.timeout.connect(self._quit_if_done)
        self._show_reminders()
        self.conversation.box.setFocus()
        self._apply_voice_settings()
        self._count_playtime()

    def _build(self) -> None:
        header = QFrame(objectName="header")
        self.model_label = SpareLabel("")
        self.clips_button = QPushButton("My clips")
        self.new_button = QPushButton("New chat")
        self.settings_button = QPushButton("Settings")
        for button in (self.clips_button, self.new_button, self.settings_button):
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(header)
        row.setContentsMargins(24, 12, 20, 12)
        row.setSpacing(10)
        row.addWidget(QLabel("A.R.C.", objectName="wordmark"))
        row.addWidget(SpareLabel("Apparently Really Clever", "tagline"))
        row.addStretch()
        self.mic_label = SpareLabel(MicState.OFF.value)
        row.addWidget(self.mic_label)
        row.addSpacing(14)
        row.addWidget(self.model_label)
        row.addSpacing(8)
        row.addWidget(self.clips_button)
        row.addWidget(self.new_button)
        row.addWidget(self.settings_button)

        self.ring = StatusRing()
        self.state_label = QLabel(objectName="stateLabel")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.banner = QFrame(objectName="banner")
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        self.retry_button = QPushButton("Try again")
        banner_row = QHBoxLayout(self.banner)
        banner_row.setContentsMargins(14, 8, 8, 8)
        banner_row.addWidget(self.banner_text, 1)
        banner_row.addWidget(self.retry_button)
        self.banner.hide()
        self.confirm_card = ConfirmCard()
        self.voice_card = VoiceSetupCard()
        self.teach_card = TeachCard()
        self.conversation = ConversationPanel()

        center = QWidget()
        center.setMaximumWidth(self.conversation.maximumWidth())
        column = QVBoxLayout(center)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        column.addWidget(self.ring, alignment=Qt.AlignmentFlag.AlignHCenter)
        column.addWidget(self.state_label)
        column.addWidget(self.banner)
        column.addWidget(self.confirm_card)
        column.addWidget(self.voice_card)
        column.addWidget(self.teach_card)
        column.addWidget(self.conversation, 1)

        self.system = SystemPanel(SystemMonitor())
        self.reminder_panel = ReminderPanel()
        self.history = HistoryPanel()
        side = QVBoxLayout()
        side.setSpacing(16)
        self.system.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        side.addWidget(self.system)
        side.addWidget(self.reminder_panel)
        side.addWidget(self.history, 1)
        chat = QWidget()
        body = QHBoxLayout(chat)
        body.setContentsMargins(20, 20, 20, 20)
        body.setSpacing(24)
        body.addLayout(side)
        # The column takes the space; the side stretches centre it on wide windows.
        body.addStretch(1)
        body.addWidget(center, 1000)
        body.addStretch(1)

        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        main.addWidget(header)
        self.pages = QStackedWidget()
        self.pages.addWidget(chat)
        self.pages.addWidget(self.gallery)
        main.addWidget(self.pages, 1)

        self.settings_panel = SettingsPanel()
        root = QWidget(objectName="root")
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addLayout(main, 1)
        outer.addWidget(self.settings_panel)
        self.setCentralWidget(root)
        self._set_state(AIState.CONNECTING)

    def _connect(self) -> None:
        self.new_button.clicked.connect(self._new_chat)
        self.clips_button.clicked.connect(self._toggle_gallery)
        self.gallery.closed.connect(self._show_chat)
        self.settings_button.clicked.connect(self._toggle_settings)
        self.retry_button.clicked.connect(self._retry)
        self.settings_panel.saved.connect(self._save_settings)
        self.settings_panel.routines_changed.connect(self._save_routines)
        self.conversation.message_sent.connect(self._ask)
        self.conversation.stop_requested.connect(self._stop)
        QShortcut(QKeySequence("Escape"), self, self._escape)
        self.conversation.mic_pressed.connect(self._press_mic)
        self.voice.mic_changed.connect(self._on_mic)
        self.voice.levels.connect(self.ring.set_levels)
        self.voice.triggered.connect(lambda: self.state_label.setText("Yes?"))
        self.voice.command.connect(self._on_command)
        self.voice.dictation_started.connect(self._on_dictation)
        self.voice.dictated.connect(self.dictation.add)
        self.dictation.aimed.connect(self._on_typing_into)
        self.dictation.for_box.connect(self._put_in_box)
        self.dictation.failed.connect(self.voice.stop_dictation)
        self.dictation.changed.connect(self.history.record)
        self.dictation.ended.connect(self._on_dictation_ended)
        self.voice.ignored.connect(self._on_ignored)
        self.voice.speaking.connect(self._on_speaking)
        self.voice.failed.connect(self.conversation.show_error)
        self.voice.setup_needed.connect(self.voice_card.offer)
        self.voice.setup_needed.connect(self._show_chat)
        self.voice.download_progress.connect(self.voice_card.set_progress)
        self.voice.download_finished.connect(self._on_download_finished)
        self.voice_card.download_requested.connect(self.voice.download)
        self.settings_panel.teach_requested.connect(self._teach)
        self.settings_panel.forget_requested.connect(self._forget_voice)
        self.teach_card.again.connect(self._teach)
        self.teach_card.cancelled.connect(self.voice.cancel_lesson)
        self.voice.lesson_progress.connect(self.teach_card.set_progress)
        self.voice.lesson_finished.connect(self._on_lesson_finished)
        self.settings_panel.memories_deleted.connect(self._delete_memories)
        self.settings_panel.stats_opened.connect(self._show_playtime)
        self.settings_panel.playtime_deleted.connect(self._delete_playtime)
        self.voice_card.cancelled.connect(self.voice.cancel_download)
        self.reminder_panel.cancelled.connect(self._cancel_reminder)
        self.background.clip_requested.connect(self._save_clip)
        self.background.open_requested.connect(self.come_to_front)
        self.background.quit_requested.connect(self._quit)
        self.bridge.acted.connect(self._on_acted)
        self.bridge.models_listed.connect(self._on_models)
        self.bridge.connection_failed.connect(self._on_offline)
        self.bridge.game_choices.connect(self.settings_panel.set_game_choices)
        self.bridge.thinking.connect(self._on_thinking)
        self.bridge.text_received.connect(self._on_text)
        self.bridge.tool_changed.connect(self._on_tool)
        self.bridge.confirm_needed.connect(self._on_confirm_needed)
        self.confirm_card.answered.connect(self.bridge.answer_confirmation)
        self.bridge.finished.connect(self._on_finished)
        self.bridge.stopped.connect(self._on_stopped)
        self.bridge.failed.connect(self._on_failed)

    def _set_state(self, state: AIState) -> None:
        self.ring.set_state(state)
        self.state_label.setText(state.value)

    def _show_idle_state(self) -> None:
        """The state when no reply is being generated."""
        if self._speaking:
            self._set_state(AIState.SPEAKING)
        elif self.voice.mic in (MicState.ONCE, MicState.LEARNING, MicState.DICTATING):
            self._set_state(AIState.LISTENING)
            if self.voice.mic is MicState.LEARNING:
                self.state_label.setText("Listening")
            elif self.voice.mic is MicState.DICTATING and self._typing_into:
                self.state_label.setText(f"Typing into {self._typing_into}")
        else:
            self._set_state(AIState.READY if self._model else AIState.OFFLINE)

    # Voice

    def _apply_voice_settings(self) -> None:
        if self.background.active:
            return
        self.voice.set_always(self.settings.always_listen)
        if self.settings.speak_replies == "always" and not self.settings.always_listen:
            self.voice.prepare_voice()

    def _on_mic(self, state: MicState) -> None:
        self.mic_label.setText(state.value)
        if state is MicState.LEARNING:
            self._show_chat()
            self.teach_card.start()
        else:
            self.teach_card.stop()
        self.conversation.set_listening(
            state in (MicState.ONCE, MicState.PREPARING, MicState.DICTATING)
        )
        if state is not MicState.DICTATING:
            self.dictation.finish()
        if self._request is None:
            self._show_idle_state()

    def _on_command(self, text: str) -> None:
        if is_clip_request(text):
            self.voice.interrupt()
            self.conversation.show_spoken(text)
            self._save_clip()
            return
        if is_gallery_request(text):
            self.voice.interrupt()
            self.conversation.show_spoken(text)
            self._open_gallery()
            return
        busy = self._request is not None or self._speaking
        self.voice.interrupt()
        if busy and _STOP_WORDS.fullmatch(text):
            self.bridge.stop()
            return
        if self._request is not None:
            # A new command replaces the reply in progress.
            self.conversation.end_reply("Interrupted")
            self._end_request()
        self._by_voice = True
        self.conversation.send_text(text)
        self._by_voice = False

    def _on_ignored(self, text: str) -> None:
        self.conversation.show_error(f"Heard “{text}”. Start with “Arc” so I know it's for me.")

    def _on_speaking(self, speaking: bool) -> None:
        self._speaking = speaking
        self.conversation.set_speaking(speaking)
        if self._request is None:
            self._show_idle_state()
            if not speaking:
                self._step_aside()

    def _on_download_finished(self, complete: bool) -> None:
        self.voice_card.finish()
        teach, self._teach_next = self._teach_next, False
        if complete:
            self._apply_voice_settings()
            if teach and not self.background.active:
                self.voice.teach()
            elif not self.settings.always_listen and not self.background.active:
                self.voice.press_mic()

    def _press_mic(self) -> None:
        self._teach_next = False
        self.dictation.cancel()
        self.voice.press_mic()

    def _teach(self) -> None:
        self._teach_next = True  # in case the speech models have to be downloaded first
        self.voice.teach()

    def _on_lesson_finished(self, error: str) -> None:
        self.teach_card.finish(error)
        self.settings_panel.set_taught(self.voice.is_taught)

    def _forget_voice(self) -> None:
        try:
            self.voice.forget()
        except OSError as exc:
            log.error("Could not delete how the user says Arc: %s", exc)
            self.settings_panel.show_error(f"Could not forget it: {exc.strerror}")
        self.settings_panel.set_taught(self.voice.is_taught)

    def _stop(self) -> None:
        self.voice.interrupt()
        self.voice.cancel_lesson()
        self._stop_dictation()
        if self._request is not None:
            self.bridge.stop()

    def _escape(self) -> None:
        if self._in_gallery and self._request is None and not self._speaking:
            self.gallery.step_back()
        else:
            self._stop()

    # Dictation

    def _on_dictation(self, start: Start) -> None:
        self.voice.interrupt()
        if not start.typed:
            self.conversation.show_spoken(start.said)
        self.ring.set_compact(True)
        self._typing_into = ""
        self.voice.chime()  # A.R.C. is often behind the app that gets the words.
        self.dictation.begin(start)

    def _on_typing_into(self, app: str) -> None:
        self._typing_into = app or "my message box"
        if self._request is None:
            self._show_idle_state()
        if not self._explained_typing and self.voice.mic is MicState.DICTATING:
            self._explained_typing = True
            self.background.alert(
                f"Typing what you say into {self._typing_into}. Say “Arc, stop” when you're done."
            )

    def _put_in_box(self, text: str) -> None:
        self._show_chat()
        self.conversation.insert_words(text)

    def _stop_dictation(self) -> None:
        self.dictation.cancel()
        self.voice.stop_dictation()

    def _on_dictation_ended(self, problem: str) -> None:
        behind = self.background.active or not self.isActiveWindow()
        if problem:
            self._show_chat()
            self.conversation.show_error(problem)
            if behind:
                self.background.alert(problem)
        elif behind and not self._quitting:
            self.voice.chime()

    # Game clips

    @property
    def _in_gallery(self) -> bool:
        return self.pages.currentWidget() is self.gallery

    def _toggle_gallery(self) -> None:
        if self._in_gallery:
            self._show_chat()
        else:
            self._open_gallery()

    def _open_gallery(self) -> None:
        self.pages.setCurrentWidget(self.gallery)
        self.clips_button.setText("Back to chat")
        self.gallery.open()

    def _show_chat(self, *_) -> None:
        if self._in_gallery:
            self.gallery.close_gallery()
            self.pages.setCurrentIndex(0)
            self.clips_button.setText("My clips")
            self.conversation.box.setFocus()

    def _save_clip(self) -> None:
        if not self._clipping:
            self._clipping = True
            self.bridge.act("save_clip")

    def _on_acted(self, event: ToolEvent) -> None:
        self.history.record(event)
        if event.status not in (ToolStatus.DONE, ToolStatus.FAILED, ToolStatus.CANCELLED):
            return
        self._clipping = False
        self.ring.set_compact(True)
        if event.status is ToolStatus.DONE:
            line = self._clip_line = clip_lines.pick(self._clip_line)
            self.conversation.say(f"{clip_lines.LINES[line]}\n\n{_literal(event.detail)}")
            if self._in_gallery and self.gallery.clip is None:
                self.gallery.refresh()
        else:
            self._show_chat()
            line = "failed"
            self.conversation.show_error(event.detail)
            if self.background.active:
                self.background.notify(event.detail)
        # Never talks over a reply. The text is there either way.
        if self.settings.speak_replies != "never" and not self._speaking and not self._request \
                and self.voice.mic is not MicState.DICTATING:
            self.voice.play_line(line)

    # Reminders

    def _check_reminders(self) -> None:
        self.dictation.typist.notice()
        for reminder in self.reminders.take_due():
            late = time.time() - reminder.due > LATE
            text = reminder.late_announcement() if late else reminder.announcement()
            self.ring.set_compact(True)
            self.conversation.say(_literal(text))
            self._unspoken.append((reminder, text))
            if self.background.active or self._in_gallery or not self.isActiveWindow():
                self.background.alert(text)
                QApplication.alert(self)
        self._show_reminders()
        self._say_reminder()
        if not self._only_waited or self._unspoken or self.reminders.waiting():
            self._linger.stop()
        elif not self._linger.isActive():
            self._linger.start()

    def _say_reminder(self) -> None:
        """Say what is due aloud, but not over a reply or while the user is talking."""
        busy = (
            self._request is not None or self._speaking or self.voice.playing
            or self.voice.mic in (
                MicState.ONCE, MicState.PREPARING, MicState.LEARNING, MicState.DICTATING
            )
        )
        if busy or not self._unspoken:
            return
        reminder, text = self._unspoken.pop(0)
        if self.settings.speak_replies == "never":
            self.voice.chime()
            return
        # Loading the speech models would take memory from a game.
        playing = self.background.active or self.game.active
        self.voice.announce(text, "timer" if reminder.kind == TIMER else "reminder", not playing)

    def _cancel_reminder(self, reminder_id: int) -> None:
        self.reminders.remove(reminder_id)
        self._show_reminders()

    def _show_reminders(self) -> None:
        waiting = self.reminders.waiting()
        low = self.height() < ROOMY
        self.reminder_panel.show_reminders(waiting, 1 if low else MAX_ROWS)
        self.system.set_compact(low and bool(waiting))

    @property
    def _only_waited(self) -> bool:
        """Whether A.R.C. was closed and only kept running for its reminders."""
        return self.background.active and not self._stays

    @property
    def _stays(self) -> bool:
        """Whether closing the window leaves A.R.C. running until it is told to quit."""
        return self.settings.clip_when_closed or self.settings.count_playtime == "always"

    def _quit_if_done(self) -> None:
        if self._only_waited and not self.reminders.waiting():
            self._quit()

    # Making room

    def _step_aside(self) -> None:
        """Leave the screen and as much memory as possible to the game that is starting."""
        if not self._leaving:
            return
        self._leaving = False
        if self.background.active:
            return
        if self.settings.clip_when_closed and self.background.available():
            self._go_to_background()
        else:
            self.showMinimized()

    def _go_to_background(self) -> None:
        """Close the window and free what a game could use. What stays is the small
        listener for clips, if that is on, counting playtime, and the reminders."""
        QApplication.setQuitOnLastWindowClosed(False)
        self._stop()
        self._show_chat()
        self._check_timer.stop()
        self.hide()
        waiting = self.reminders.waiting()[:MAX_READY]
        self.voice.release(
            [r.announcement() for r in waiting] if self.settings.speak_replies != "never" else []
        )
        if self.settings.count_playtime == "always":
            self.background.start(self.settings.clip_when_closed, "counting how long you play")
        else:
            self.background.start(self.settings.clip_when_closed)
        if self._model:
            self.bridge.release_model(self._model)

    def _quit(self) -> None:
        self._quitting = True
        self.close()
        QApplication.quit()

    # Connection

    def _check_connection(self) -> None:
        if self._request is None:
            self.bridge.refresh_models()

    def _retry(self) -> None:
        self._set_state(AIState.CONNECTING)
        self.bridge.refresh_models()

    def _on_models(self, names: list[str]) -> None:
        self._installed = names
        self._model = pick_model(self.settings.model, names)
        self.settings_panel.set_installed_models(names)
        if self._model:
            self._show_model()
            self.banner.hide()
        else:
            self.model_label.setText("")
            self._show_banner(
                f"The model {self.settings.model} is not installed. Choose another one in "
                f"Settings, or run: ollama pull {self.settings.model}"
            )
        self.conversation.set_online(self._model is not None)
        if self._request is None:
            self._show_idle_state()

    def _show_model(self) -> None:
        self.model_label.setText("Game mode" if self.game.active else self._model or "")

    def _on_offline(self, message: str) -> None:
        self._model = None
        self.model_label.setText("")
        self.conversation.set_online(False)
        self._show_banner(message)
        if self._request is None:
            self._show_idle_state()

    def _show_banner(self, text: str) -> None:
        self.banner_text.setText(text)
        self.banner.show()

    # Replies

    def _ask(self, text: str) -> None:
        if is_clip_request(text):
            self.conversation.end_reply()
            self._save_clip()
            return
        if is_gallery_request(text):
            self.conversation.end_reply()
            self._open_gallery()
            return
        self._stop_dictation()
        if start := find_dictation(text, typed=True):
            self.conversation.end_reply()
            if start.words:  # Everything is here already, so there is nothing to listen for.
                self.dictation.begin(start)
                self.dictation.finish()
            else:
                self.voice.dictate(start)
            return
        self._show_chat()  # with the reply, and anything that has to be confirmed
        self._leaving = False
        self.ring.set_compact(True)
        self._answered = False
        self.voice.interrupt()
        speak = self.settings.speak_replies
        self._speak_reply = speak == "always" or (speak == "voice" and self._by_voice)
        if self._speak_reply:
            self.voice.begin_reply()
        self._set_state(AIState.WAITING)
        self._request = self.bridge.ask(text, self._model)

    def _on_thinking(self, request: int) -> None:
        if request == self._request and self.ring.state is AIState.WAITING:
            self._set_state(AIState.THINKING)

    def _on_text(self, request: int, text: str) -> None:
        if request != self._request:
            return
        if self.ring.state is not AIState.RESPONDING:
            self._set_state(AIState.RESPONDING)
        self._answered = True
        self.ring.pulse()
        self.conversation.add_text(text)
        if self._speak_reply:
            self.voice.feed(text)

    def _on_tool(self, request: int, event: ToolEvent) -> None:
        # The history also records what happened to a reply that was stopped.
        self.history.record(event)
        if request != self._request:
            return
        self._answered = True
        if event.status is ToolStatus.DONE and self.settings_panel.is_open:
            self.settings_panel.set_memories(self.memories.all())
        if event.status is ToolStatus.CONFIRMING:
            return  # The card appears with the first question.
        if self.confirm_card.isVisible():
            self.confirm_card.hide()
            self.conversation.box.setFocus()
        running = event.status is ToolStatus.RUNNING
        self._set_state(AIState.ACTING if running else AIState.WAITING)

    def _on_confirm_needed(self, request: int, question: ConfirmRequest) -> None:
        if request == self._request:
            self._set_state(AIState.CONFIRMING)
            self.confirm_card.ask(question)
            if self._speak_reply and question.step == 1:
                self.voice.feed("\n\nPlease confirm that on the screen.\n\n")

    def _on_finished(self, request: int, final: ChatChunk) -> None:
        if request != self._request:
            return
        if not self._answered:
            self._on_failed(request, "The model returned an empty reply. Try again.")
            return
        note = ""
        if final.seconds > 0:
            note = f"{final.tokens / final.seconds:.0f} tokens per second"
        if final.done_reason == "length":
            note = "Stopped at the length limit. Say “continue” for more."
        self.conversation.end_reply(note)
        spoken = self._speak_reply
        self._end_request()
        self._show_model()
        if self.game.game_opened:
            self.game.game_opened = False
            self._leaving = True
            # Normally it leaves when the spoken reply ends. This is in case none comes.
            QTimer.singleShot(LEAVE_MS if spoken else 0, self, self._step_aside)

    def _on_stopped(self, request: int) -> None:
        if request == self._request:
            self.conversation.end_reply("Stopped")
            self._end_request()

    def _on_failed(self, request: int, message: str) -> None:
        if request != self._request:
            return
        self.conversation.end_reply("Interrupted")
        self.conversation.show_error(message)
        if self._speak_reply:
            self.voice.feed(f"\n\n{message}\n\n")
        if not self._answered:
            self.conversation.restore_unanswered()
        self._end_request()
        self._check_connection()

    def _end_request(self) -> None:
        self._request = None
        self.confirm_card.hide()
        if self._speak_reply:
            self.voice.end_reply()
        self._speak_reply = False
        self._show_idle_state()

    def _new_chat(self) -> None:
        self._show_chat()
        self.voice.interrupt()
        self.bridge.new_conversation()
        self._end_request()
        self.conversation.clear()
        self.ring.set_compact(False)

    # Settings

    def _toggle_settings(self) -> None:
        if self.settings_panel.is_open:
            self.settings_panel.close_panel()
        else:
            self.settings_panel.set_taught(self.voice.is_taught)
            self.settings_panel.set_memories(self.memories.all())
            self.settings_panel.open_panel(self.settings)
            self.bridge.list_game_choices()

    def _store_settings(self, settings: Settings) -> str:
        """Save and apply them. Returns what went wrong, or ""."""
        try:
            self._store.save(settings)
        except OSError as exc:
            log.error("Could not save settings: %s", exc)
            return f"Could not save the settings: {exc.strerror}"
        self.settings = settings
        tone.set_level(settings.sarcasm)
        self.bridge.apply_settings(settings)
        self._count_playtime()
        return ""

    def _save_settings(self, settings: Settings) -> None:
        if problem := self._store_settings(settings):
            self.settings_panel.show_error(problem)
            return
        self.settings_panel.close_panel()
        self._apply_voice_settings()

    def _save_routines(self, routines: list[Routine]) -> None:
        if problem := self._store_settings(replace(self.settings, routines=routines)):
            self.settings_panel.editor.show_error(problem)
        else:
            self.settings_panel.routines_saved(routines)

    def _delete_memories(self, ids: list[int]) -> None:
        problem = ""
        try:
            self.memories.remove(ids)
        except ToolError as exc:
            problem = str(exc)
        self.settings_panel.set_memories(self.memories.all())
        self.settings_panel.memory_page.show_error(problem)

    def _count_playtime(self) -> None:
        if self.settings.count_playtime == "off":
            self.playtime.stop()
        else:
            self.playtime.start()

    def _show_playtime(self) -> None:
        self.settings_panel.set_playtime(self.playtime)

    def _delete_playtime(self, names: list[str]) -> None:
        problem = ""
        try:
            self.playtime.remove(names)
        except ToolError as exc:
            problem = str(exc)
        self._show_playtime()
        self.settings_panel.stats_page.show_error(problem)

    def come_to_front(self) -> None:
        if self.background.active:
            self.background.stop()
            QApplication.setQuitOnLastWindowClosed(True)
            self._check_timer.start()
            self._check_connection()
            self._apply_voice_settings()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._show_reminders()

    def closeEvent(self, event) -> None:
        self._layout.setValue("geometry", self.saveGeometry())
        leaving = self._quitting or QGuiApplication.instance().isSavingSession()
        stay = self._stays or self.reminders.waiting()
        if stay and self.background.available() and not leaving:
            event.ignore()
            if not self.background.active:
                self._go_to_background()
            return
        self.background.stop()
        self._check_timer.stop()
        self._due_timer.stop()
        self._linger.stop()
        self.gallery.close_gallery()
        self.playtime.stop()
        self.dictation.shutdown()
        self.voice.shutdown()
        self.bridge.shutdown()
        super().closeEvent(event)
