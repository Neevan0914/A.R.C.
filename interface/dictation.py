"""Carries dictated words from the microphone to the app they belong in."""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from computer.typist import Typist, app_name
from computer.windows_api import Window
from core.tools import ToolError, ToolEvent, ToolStatus
from voice.dictation import Start, clean

log = logging.getLogger(__name__)


@dataclass(eq=False)
class _Session:
    id: int
    app: str  # as it was named, or ""
    target: Window | None = None  # None: A.R.C.'s own message box
    aimed: bool = False
    typed: bool = False  # something, so the next words need a space
    words: int = 0
    waiting: int = 0  # jobs that aren't done yet
    lost: list[str] = field(default_factory=list)
    error: str = ""
    stopped: bool = False  # nothing more may be typed
    cancelled: bool = False
    closing: bool = False

    @property
    def title(self) -> str:
        if self.target:
            return f"Type into {app_name(self.target)}"
        return "Type into the message box" if self.aimed else "Type what you say"


class Dictation(QObject):
    aimed = Signal(str)  # the app that the words go to, or "" for the message box
    for_box = Signal(str)  # words for the message box
    failed = Signal()  # typing isn't possible anymore, so listening can stop
    changed = Signal(object)  # ToolEvent, for the history. Never holds what was said.
    ended = Signal(str)  # with what went wrong, or ""

    _worked = Signal(object, str, str, bool)

    def __init__(self, typist: Typist, new_id: Callable[[], int]) -> None:
        super().__init__()
        self.typist, self._new_id = typist, new_id
        self._session: _Session | None = None
        # One thread, so everything is typed in the order it was said.
        self._worker = ThreadPoolExecutor(1, "arc-typist")
        self._worked.connect(self._on_worked)

    @property
    def active(self) -> bool:
        return self._session is not None

    def begin(self, start: Start) -> None:
        self.cancel()
        session = self._session = _Session(self._new_id(), start.app)
        self._report(session, ToolStatus.RUNNING)
        self._submit(session, start.words)

    def add(self, text: str) -> None:
        if self._session and (text := clean(text)):
            self._submit(self._session, text)

    def finish(self) -> None:
        """No more words will come. Those that were said are still typed."""
        session, self._session = self._session, None
        if session:
            session.closing = True
            self._close_if_done(session)

    def cancel(self) -> None:
        """Type nothing more, not even what was already said."""
        if self._session:
            self._session.stopped = self._session.cancelled = True
            self.finish()

    def shutdown(self) -> None:
        self.cancel()
        self._worker.shutdown(wait=True)

    def _submit(self, session: _Session, text: str) -> None:
        session.waiting += 1
        self._worker.submit(self._work, session, text)

    def _work(self, session: _Session, text: str) -> None:
        """Runs on the typing thread, because Windows may take a moment."""
        error, box = "", False
        if not session.stopped:
            try:
                if not session.aimed:
                    session.target = self.typist.aim(session.app)
                    session.aimed = True
                elif session.target is None:
                    session.target = self.typist.front()  # the user has clicked on an app
                if text and session.target is None:
                    box = True
                elif text and not session.stopped:
                    self.typist.type(session.target, f" {text}" if session.typed else text)
                    session.typed = True
            except ToolError as exc:
                error = str(exc)
            except Exception:
                log.exception("Typing failed")
                error = "The words could not be typed. Details are in arc.log."
            if error:
                session.stopped = True
        elif text:
            error = "stopped"
        self._worked.emit(session, text, error, box)

    def _on_worked(self, session: _Session, text: str, error: str, box: bool) -> None:
        session.waiting -= 1
        if error:
            if text:
                session.lost.append(text)
            if not session.error and not session.cancelled:
                session.error = error
                self.failed.emit()
        else:
            session.words += len(text.split())
            if session is self._session:
                self._report(session, ToolStatus.RUNNING)
                self.aimed.emit(app_name(session.target) if session.target else "")
            if box:
                self.for_box.emit(text)
        self._close_if_done(session)

    def _close_if_done(self, session: _Session) -> None:
        if not session.closing or session.waiting:
            return
        message = session.error
        if message:
            self._report(session, ToolStatus.FAILED, message)
            if session.lost:
                message += f" Not typed: “{' '.join(session.lost)}”"
        elif session.words:
            self._report(session, ToolStatus.DONE)
        else:
            self._report(session, ToolStatus.CANCELLED, "Nothing was typed.")
        self.ended.emit(message)

    def _report(self, session: _Session, status: ToolStatus, detail: str = "") -> None:
        self.changed.emit(ToolEvent(session.id, session.title, status, detail))
