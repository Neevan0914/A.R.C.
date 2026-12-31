"""Listens to the microphone and turns speech into commands."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

import numpy as np

from voice.audio import MIC_BLOCK, MIC_RATE, AudioError, Microphone, spectrum
from voice.trigger import find_command

log = logging.getLogger(__name__)

NO_SPEECH_SECONDS = 8.0  # how long the mic button waits for speech
AFTER_TRIGGER_SECONDS = 8.0  # how long a lone "Arc" waits for the command


class SpeechDetector(Protocol):
    def feed(self, block: np.ndarray) -> list[np.ndarray]:
        """Take one block. Returns utterances that have just ended."""

    @property
    def speaking(self) -> bool: ...

    def reset(self) -> None: ...


class Recognizer(Protocol):
    def transcribe(self, samples: np.ndarray, lean: float = ...) -> str:
        """`lean` is how much to favour hearing "Arc"."""


class Mode(Enum):
    ONCE = "once"  # after the mic button: one command, then off
    ALWAYS = "always"  # until it is switched off


@dataclass
class ListenerEvents:
    """Called from the listening thread."""

    levels: Callable[[list[float]], None]
    hearing: Callable[[bool], None]  # someone is speaking, or stopped
    triggered: Callable[[], None]  # "Arc" was heard without a command yet
    command: Callable[[str], None]
    ignored: Callable[[str], None]  # speech that did not start with "Arc"
    stopped: Callable[[str], None]  # listening ended, with an error or ""


class Listener:
    def __init__(
        self, detector: SpeechDetector, recognizer: Recognizer, events: ListenerEvents,
        microphone=Microphone,
    ) -> None:
        self._detector, self._recognizer = detector, recognizer
        self._events = events
        self._make_microphone = microphone
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, mode: Mode) -> None:
        self.stop()
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(mode, self._stop), name="arc-listener", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop and wait, so that nothing more is heard afterwards."""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread and thread is not threading.current_thread():
            thread.join(timeout=5)

    def _run(self, mode: Mode, stop: threading.Event) -> None:
        # About ten seconds of audio, so recognition can be briefly behind.
        blocks: queue.Queue[np.ndarray] = queue.Queue(maxsize=10 * MIC_RATE // MIC_BLOCK)

        def receive(block: np.ndarray) -> None:
            try:
                blocks.put_nowait(block)
            except queue.Full:
                pass

        microphone = self._make_microphone(receive)
        error = ""
        try:
            self._detector.reset()
            microphone.start()
            self._listen(mode, stop, blocks, microphone)
        except AudioError as exc:
            error = str(exc)
        except Exception:
            log.exception("Listening failed")
            error = "Listening stopped because something went wrong. Details are in arc.log."
        finally:
            microphone.stop()
            self._events.hearing(False)
            self._events.stopped(error)

    def _listen(self, mode, stop, blocks, microphone) -> None:
        speaking = False
        triggered_until = 0.0
        deadline = time.monotonic() + NO_SPEECH_SECONDS
        while not stop.is_set():
            try:
                block = blocks.get(timeout=1.0)
            except queue.Empty:
                if not microphone.active:
                    raise AudioError("The microphone was disconnected.") from None
                continue
            self._events.levels(spectrum(block, MIC_RATE))
            utterances = self._detector.feed(block)
            if self._detector.speaking != speaking:
                speaking = not speaking
                self._events.hearing(speaking)
            for samples in utterances:
                text = self._recognizer.transcribe(samples).strip()
                if stop.is_set() or not text:
                    continue
                command = find_command(
                    text, expected=mode is Mode.ONCE,
                    check=lambda lean: find_command(
                        self._recognizer.transcribe(samples, lean)
                    ) is not None,
                )
                if command is None and time.monotonic() < triggered_until:
                    command = text
                if command:
                    triggered_until = 0.0
                    self._events.command(command)
                    if mode is Mode.ONCE:
                        return
                elif command == "":
                    # Counted from now, because the pause after "Arc" is natural.
                    triggered_until = time.monotonic() + AFTER_TRIGGER_SECONDS
                    deadline = triggered_until
                    self._events.triggered()
                else:
                    self._events.ignored(text)
                    if mode is Mode.ONCE:
                        return
            if speaking:
                deadline = max(deadline, time.monotonic() + 1)
                if triggered_until:
                    triggered_until = max(triggered_until, time.monotonic() + 3)
            elif mode is Mode.ONCE and time.monotonic() > deadline:
                return
