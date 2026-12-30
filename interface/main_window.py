"""The main window: lays out the panels and tracks the assistant's state."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from computer.system_info import SystemMonitor
from config.settings import Settings, SettingsStore
from core.assistant import pick_model
from core.ollama_client import ChatChunk
from core.tools import ConfirmRequest, Tool, ToolEvent, ToolStatus
from interface.bridge import AssistantBridge
from interface.confirm_card import ConfirmCard
from interface.conversation_panel import ConversationPanel
from interface.history_panel import HistoryPanel
from interface.settings_panel import SettingsPanel
from interface.status_ring import AIState, StatusRing
from interface.system_panel import SystemPanel

log = logging.getLogger(__name__)
CHECK_INTERVAL_MS = 10_000


class MainWindow(QMainWindow):
    def __init__(self, store: SettingsStore, tools: list[Tool]) -> None:
        super().__init__()
        self._store = store
        self.settings = store.load()
        self.bridge = AssistantBridge(self.settings, tools)
        self._installed: list[str] = []
        self._model: str | None = None  # the installed model in use
        self._request: int | None = None  # the reply being generated
        self._answered = False  # whether this reply has said or done anything

        self.setWindowTitle("A.R.C.")
        self.setMinimumSize(860, 600)
        self.resize(1180, 760)
        self._build()
        self._connect()

        self._check_timer = QTimer(self)
        self._check_timer.setInterval(CHECK_INTERVAL_MS)
        self._check_timer.timeout.connect(self._check_connection)
        self._check_timer.start()
        self._check_connection()
        self.conversation.box.setFocus()

    def _build(self) -> None:
        header = QFrame(objectName="header")
        self.model_label = QLabel("", objectName="muted")
        self.new_button = QPushButton("New chat")
        self.settings_button = QPushButton("Settings")
        row = QHBoxLayout(header)
        row.setContentsMargins(24, 12, 20, 12)
        row.setSpacing(10)
        row.addWidget(QLabel("A.R.C.", objectName="wordmark"))
        row.addWidget(QLabel("Apparently Really Clever", objectName="tagline"))
        row.addStretch()
        row.addWidget(self.model_label)
        row.addSpacing(8)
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
        column.addWidget(self.conversation, 1)

        self.system = SystemPanel(SystemMonitor())
        self.history = HistoryPanel()
        side = QVBoxLayout()
        side.setSpacing(16)
        side.addWidget(self.system)
        side.addWidget(self.history, 1)
        body = QHBoxLayout()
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
        main.addLayout(body, 1)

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
        self.settings_button.clicked.connect(self._toggle_settings)
        self.retry_button.clicked.connect(self._retry)
        self.settings_panel.saved.connect(self._save_settings)
        self.conversation.message_sent.connect(self._ask)
        self.conversation.stop_requested.connect(self.bridge.stop)
        self.bridge.models_listed.connect(self._on_models)
        self.bridge.connection_failed.connect(self._on_offline)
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
            self.model_label.setText(self._model)
            self.banner.hide()
        else:
            self.model_label.setText("")
            self._show_banner(
                f"The model {self.settings.model} is not installed. Choose another one in "
                f"Settings, or run: ollama pull {self.settings.model}"
            )
        self.conversation.set_online(self._model is not None)
        if self._request is None:
            self._set_state(AIState.READY if self._model else AIState.OFFLINE)

    def _on_offline(self, message: str) -> None:
        self._model = None
        self.model_label.setText("")
        self.conversation.set_online(False)
        self._show_banner(message)
        if self._request is None:
            self._set_state(AIState.OFFLINE)

    def _show_banner(self, text: str) -> None:
        self.banner_text.setText(text)
        self.banner.show()

    # Replies

    def _ask(self, text: str) -> None:
        self.ring.set_compact(True)
        self._answered = False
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

    def _on_tool(self, request: int, event: ToolEvent) -> None:
        # The history also records what happened to a reply that was stopped.
        self.history.record(event)
        if request != self._request:
            return
        self._answered = True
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
        self._end_request()

    def _on_stopped(self, request: int) -> None:
        if request == self._request:
            self.conversation.end_reply("Stopped")
            self._end_request()

    def _on_failed(self, request: int, message: str) -> None:
        if request != self._request:
            return
        self.conversation.end_reply("Interrupted")
        self.conversation.show_error(message)
        if not self._answered:
            self.conversation.restore_unanswered()
        self._end_request()
        self._check_connection()

    def _end_request(self) -> None:
        self._request = None
        self.confirm_card.hide()
        self._set_state(AIState.READY if self._model else AIState.OFFLINE)

    def _new_chat(self) -> None:
        self.bridge.new_conversation()
        self._end_request()
        self.conversation.clear()
        self.ring.set_compact(False)

    # Settings

    def _toggle_settings(self) -> None:
        if self.settings_panel.is_open:
            self.settings_panel.close_panel()
        else:
            self.settings_panel.open_panel(self.settings)

    def _save_settings(self, settings: Settings) -> None:
        try:
            self._store.save(settings)
        except OSError as exc:
            log.error("Could not save settings: %s", exc)
            self.settings_panel.show_error(f"Could not save the settings: {exc.strerror}")
            return
        self.settings = settings
        self.settings_panel.close_panel()
        self.bridge.apply_settings(settings)

    def closeEvent(self, event) -> None:
        self._check_timer.stop()
        self.bridge.shutdown()
        super().closeEvent(event)
