"""Connects the async assistant to the Qt interface with thread-safe signals."""

from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing

from PySide6.QtCore import QObject, Signal

from computer.screen import TakePicture
from computer.system_info import SystemMonitor
from computer.weather import Weather
from config.settings import Settings
from core.assistant import Assistant
from core.briefing import briefing_tool
from core.game_mode import GameMode
from core.gaming_stats import GamingStats
from core.memories import Memories
from core.ollama_client import OllamaError
from core.reminders import Reminders, reminder_tools
from core.routines import Routines
from core.tools import ConfirmRequest, Tool, ToolBox, ToolEvent
from utils.async_runner import AsyncRunner

log = logging.getLogger(__name__)


class AssistantBridge(QObject):
    """Every public method returns at once; results arrive as signals.

    Reply signals carry the id returned by ask(), so late signals from a
    stopped reply can be told apart from the current one.
    """

    models_listed = Signal(list)
    connection_failed = Signal(str)
    thinking = Signal(int)
    text_received = Signal(int, str)
    tool_changed = Signal(int, object)  # ToolEvent
    confirm_needed = Signal(int, object)  # ConfirmRequest
    acted = Signal(object)  # ToolEvent of an action the app started itself
    finished = Signal(int, object)  # the final ChatChunk
    stopped = Signal(int)
    failed = Signal(int, str)
    game_choices = Signal(list, list, list)  # games, other apps, open programs

    def __init__(
        self, settings: Settings, tools: list[Tool], game: GameMode, routines: Routines,
        reminders: Reminders, weather: Weather, memories: Memories,
        camera: TakePicture | None = None, stats: GamingStats | None = None,
    ) -> None:
        super().__init__()
        self._runner = AsyncRunner()
        self._toolbox = ToolBox([
            *tools, *reminder_tools(reminders),
            briefing_tool(
                reminders, weather, SystemMonitor(), lambda: self._assistant.settings.place
            ),
        ])
        self._assistant = Assistant(
            settings, self._toolbox, game, routines, reminders, memories, camera, stats
        )
        self._game = game
        self._task: asyncio.Task | None = None
        # Starting, stopping and clearing happen strictly one after another.
        self._lock = asyncio.Lock()
        self._next_id = 0
        self._question: ConfirmRequest | None = None
        self._answer: asyncio.Future[bool] | None = None

    def new_action_id(self) -> int:
        return self._toolbox.new_id()

    def refresh_models(self) -> None:
        self._runner.submit(self._refresh_models())

    def list_game_choices(self) -> None:
        self._runner.submit(self._list_game_choices())

    def ask(self, text: str, model: str) -> int:
        self._next_id += 1
        self._runner.submit(self._start(self._next_id, text, model))
        return self._next_id

    def stop(self) -> None:
        self._runner.submit(self._stop())

    def act(self, tool: str) -> None:
        """Run an action without the AI. It is refused if it needs confirmation."""
        self._runner.submit(self._act(tool))

    def release_model(self, model: str) -> None:
        """Stop the reply and free the AI's graphics memory. The next question reloads it."""
        self._runner.submit(self._release_model(model))

    def answer_confirmation(self, request: ConfirmRequest, confirmed: bool) -> None:
        self._runner.submit(self._answer_confirmation(request, confirmed))

    def new_conversation(self) -> None:
        self._runner.submit(self._clear())

    def apply_settings(self, settings: Settings) -> None:
        self._runner.submit(self._apply(settings))

    def shutdown(self) -> None:
        try:
            self._runner.submit(self._close()).result(timeout=3)
        except Exception:
            log.exception("Shutdown was not clean")
        self._runner.stop()

    # The coroutines below all run on the background thread.

    async def _refresh_models(self) -> None:
        try:
            self.models_listed.emit(await self._assistant.list_models())
        except OllamaError as exc:
            self.connection_failed.emit(str(exc))
        except Exception:
            log.exception("Listing models failed")
            self.connection_failed.emit("Something went wrong while contacting Ollama.")

    async def _list_game_choices(self) -> None:
        try:
            self.game_choices.emit(*await asyncio.to_thread(self._game.choices))
        except Exception:
            log.exception("Listing games failed")
            self.game_choices.emit([], [], [])

    async def _start(self, request_id: int, text: str, model: str) -> None:
        async with self._lock:
            await self._cancel_reply()
            self._task = asyncio.create_task(self._reply(request_id, text, model))

    async def _stop(self) -> None:
        async with self._lock:
            await self._cancel_reply()

    async def _reply(self, request_id: int, text: str, model: str) -> None:
        final = None

        async def confirm(request: ConfirmRequest) -> bool:
            self._question = request
            self._answer = asyncio.get_running_loop().create_future()
            self.confirm_needed.emit(request_id, request)
            return await self._answer

        def notify(event: ToolEvent) -> None:
            self.tool_changed.emit(request_id, event)

        try:
            async with aclosing(
                self._assistant.ask(text, model, confirm, notify)
            ) as stream:
                async for chunk in stream:
                    if chunk.thinking:
                        self.thinking.emit(request_id)
                    if chunk.content:
                        self.text_received.emit(request_id, chunk.content)
                    if chunk.done:
                        final = chunk
            self.finished.emit(request_id, final)
        except asyncio.CancelledError:
            self.stopped.emit(request_id)
        except OllamaError as exc:
            self.failed.emit(request_id, str(exc))
        except Exception:
            log.exception("Reply failed")
            self.failed.emit(request_id, "Something went wrong. Details are in arc.log.")

    async def _act(self, tool: str) -> None:
        async def refuse(_: ConfirmRequest) -> bool:
            return False

        await self._toolbox.execute(tool, {}, refuse, self.acted.emit)

    async def _release_model(self, model: str) -> None:
        async with self._lock:
            await self._cancel_reply()
            try:
                await self._assistant.unload(model)
            except OllamaError as exc:
                log.info("The AI model was not unloaded: %s", exc)

    async def _answer_confirmation(self, request: ConfirmRequest, confirmed: bool) -> None:
        # Compared by identity: a late click must not answer a newer question.
        if request is self._question and self._answer and not self._answer.done():
            self._answer.set_result(confirmed)

    async def _cancel_reply(self) -> None:
        """Stop the reply and wait until it has ended. Call with the lock held."""
        task, self._task = self._task, None
        if task and not task.done():
            task.cancel()
            await asyncio.wait([task])

    async def _clear(self) -> None:
        async with self._lock:
            await self._cancel_reply()
            self._assistant.conversation.clear()

    async def _apply(self, settings: Settings) -> None:
        async with self._lock:
            await self._cancel_reply()
            self._assistant.settings = settings
        await self._refresh_models()

    async def _close(self) -> None:
        await self._stop()
        await self._assistant.close()
