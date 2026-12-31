"""Speaks replies sentence by sentence, and can be interrupted at any moment."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from voice.audio import AudioError, Player

log = logging.getLogger(__name__)
_END = object()


class Synthesizer(Protocol):
    def speak(
        self, text: str, cancelled: Callable[[], bool]
    ) -> tuple[np.ndarray, int]:
        """Audio for `text` and its sample rate. May end early when cancelled."""


@dataclass
class SpeakerEvents:
    """Called from the speaking or audio thread."""

    levels: Callable[[list[float]], None]
    started: Callable[[], None]
    finished: Callable[[str], None]  # with an error or ""


class Speaker:
    """One reply is a series of say() calls that ends with finish()."""

    def __init__(self, synthesizer: Synthesizer, events: SpeakerEvents, player=Player) -> None:
        self._synthesizer = synthesizer
        self._events = events
        self._player = player(events.levels)
        self._queue: queue.Queue = queue.Queue()
        self._reply = 0  # goes up on interrupt, which makes older work stale
        self._thread = threading.Thread(target=self._run, name="arc-speaker", daemon=True)
        self._thread.start()

    def say(self, sentence: str) -> None:
        self._queue.put((self._reply, sentence))

    def play(self, samples: np.ndarray, rate: int) -> None:
        """Queue a sound among the sentences."""
        self._queue.put((self._reply, (samples, rate)))

    def finish(self) -> None:
        self._queue.put((self._reply, _END))

    def interrupt(self) -> None:
        self._reply += 1
        self._player.stop()

    def close(self) -> None:
        self.interrupt()
        self._queue.put((self._reply, None))
        self._thread.join(timeout=5)
        self._player.close()

    def _run(self) -> None:
        talking = False
        error = ""
        current = 0
        while True:
            reply, item = self._queue.get()
            if talking and reply != current:
                talking = False
                self._events.finished("")
            if item is None:
                return
            current = reply
            if reply != self._reply:
                continue
            if item is _END:
                self._wait(reply)
                if talking or error:
                    self._events.finished(error)
                talking, error = False, ""
                continue
            if error:
                continue
            try:
                if isinstance(item, tuple):
                    samples, rate = item
                else:
                    samples, rate = self._synthesizer.speak(item, lambda: reply != self._reply)
                if reply == self._reply and len(samples):
                    if not talking:
                        talking = True
                        self._events.started()
                    self._player.play(samples, rate)
                    if reply != self._reply:  # interrupted at just this moment
                        self._player.stop()
            except AudioError as exc:
                error = str(exc)
            except Exception:
                log.exception("Speaking failed")
                error = "The reply could not be spoken. Details are in arc.log."

    def _wait(self, reply: int) -> None:
        while reply == self._reply and not self._player.idle.wait(0.05):
            pass
