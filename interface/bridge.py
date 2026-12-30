"""Connects the async assistant to the Qt interface with thread-safe signals."""

from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing

from PySide6.QtCore import QObject, Signal

from config.settings import Settings
from core.assistant import Assistant
from core.ollama_client import OllamaError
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
    finished = Signal(int, object)  # the final ChatChunk
    stopped = Signal(int)
    failed = Signal(int, str)

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._runner = AsyncRunner()
        self._assistant = Assistant(settings)
        self._task: asyncio.Task | None = None
        self._next_id = 0

    def refresh_models(self) -> None:
        self._runner.submit(self._refresh_models())

    def ask(self, text: str, model: str) -> int:
        self._next_id += 1
        self._runner.submit(self._start(self._next_id, text, model))
        return self._next_id

    def stop(self) -> None:
        self._runner.submit(self._cancel_reply())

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

    async def _start(self, request_id: int, text: str, model: str) -> None:
        await self._cancel_reply()
        self._task = asyncio.create_task(self._reply(request_id, text, model))

    async def _reply(self, request_id: int, text: str, model: str) -> None:
        final = None
        try:
            async with aclosing(self._assistant.ask(text, model)) as stream:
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

    async def _cancel_reply(self) -> None:
        task, self._task = self._task, None
        if task and not task.done():
            task.cancel()
            await asyncio.wait([task])

    async def _clear(self) -> None:
        await self._cancel_reply()
        self._assistant.conversation.clear()

    async def _apply(self, settings: Settings) -> None:
        await self._cancel_reply()
        self._assistant.settings = settings
        await self._refresh_models()

    async def _close(self) -> None:
        await self._cancel_reply()
        await self._assistant.close()
