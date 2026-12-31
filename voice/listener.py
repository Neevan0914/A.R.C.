"""Listens to the microphone and turns speech into commands."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

import numpy as np

from voice.audio import MIC_BLOCK, MIC_RATE, AudioError, Microphone, spectrum
from voice.dictation import (
    Start, ends_like_stop, find_dictation, has_arc, is_lone_arc, is_stop, split_stop,
    without_lean,
)
from voice.taught import Lesson, TaughtArc
from voice.trigger import find_command, find_taught

log = logging.getLogger(__name__)

NO_SPEECH_SECONDS = 8.0  # how long the mic button waits for speech
LESSON_SECONDS = 20.0  # how long a lesson waits for the next "Arc"
AFTER_TRIGGER_SECONDS = 8.0  # how long a lone "Arc" waits for the command

DICTATION_SECONDS = 15.0  # how long a dictation waits for more words
LONE_ARC_SECONDS = 3.0  # the same, after "Arc" on its own


class SpeechDetector(Protocol):
    def feed(self, block: np.ndarray) -> list[np.ndarray]:
        """Take one block. Returns utterances that have just ended."""

    @property
    def speaking(self) -> bool: ...

    def reset(self) -> None: ...


class Recognizer(Protocol):
    def transcribe(self, samples: np.ndarray, lean: float | None = ...) -> str:
        """`lean` is how much to favour hearing "Arc", or None for not at all."""


class Mode(Enum):
    ONCE = "once"  # after the mic button: one command, then off
    ALWAYS = "always"  # until it is switched off
    LEARN = "learn"  # collects how the user says "Arc"
    DICTATE = "dictate"  # everything is text to type, until "Arc, stop"


@dataclass
class ListenerEvents:
    """Called from the listening thread."""

    levels: Callable[[list[float]], None]
    hearing: Callable[[bool], None]  # someone is speaking, or stopped
    triggered: Callable[[], None]  # "Arc" was heard without a command yet
    command: Callable[[str], None]
    ignored: Callable[[str], None]  # speech that did not start with "Arc"
    stopped: Callable[[str], None]  # listening ended, with an error or ""
    taken: Callable[[int, str], None]  # good takes of a lesson, and what was wrong with this one
    # "Arc, type this" was heard. Returns whether to go along with it.
    dictate: Callable[[Start], bool] = lambda start: True
    dictated: Callable[[str], None] = lambda text: None  # words to type


class Listener:
    def __init__(
        self, detector: SpeechDetector, recognizer: Recognizer, events: ListenerEvents,
        microphone=Microphone, taught: TaughtArc | None = None,
    ) -> None:
        self._detector, self._recognizer = detector, recognizer
        self._events = events
        self._make_microphone = microphone
        self.taught = taught  # may be replaced while listening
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
            if mode is Mode.LEARN:
                self._learn(stop, blocks, microphone)
            elif mode is Mode.DICTATE:
                self._dictate(stop, blocks, microphone)
            else:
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

    def _hear(self, stop, blocks, microphone) -> Iterator[tuple[list[np.ndarray], bool]]:
        """After each block: the utterances that ended, and whether someone is speaking."""
        speaking = False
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
            yield utterances, speaking

    def _learn(self, stop, blocks, microphone) -> None:
        lesson = Lesson()
        deadline = time.monotonic() + LESSON_SECONDS
        for utterances, speaking in self._hear(stop, blocks, microphone):
            for samples in utterances:
                problem = lesson.add(samples)
                if stop.is_set():
                    return
                if lesson.result:
                    self.taught = lesson.result
                self._events.taken(lesson.count, problem)
                if lesson.result:
                    return
                if lesson.failed:
                    raise AudioError(
                        "I couldn't find five that sounded alike. Try again somewhere quieter."
                    )
            if utterances or speaking:
                deadline = time.monotonic() + LESSON_SECONDS
            elif time.monotonic() > deadline:
                raise AudioError("I didn't hear anything. Check your microphone and try again.")

    def _listen(self, mode, stop, blocks, microphone) -> None:
        triggered_until = 0.0
        deadline = time.monotonic() + NO_SPEECH_SECONDS
        for utterances, speaking in self._hear(stop, blocks, microphone):
            for samples in utterances:
                text = self._recognizer.transcribe(samples).strip()
                if stop.is_set() or not (text or self.taught):
                    continue
                command = find_command(
                    text, expected=mode is Mode.ONCE,
                    check=lambda lean: find_command(
                        self._recognizer.transcribe(samples, lean)
                    ) is not None,
                )
                if command is None:
                    if self.taught:
                        command = find_taught(
                            text, samples, self.taught, self._recognizer.transcribe,
                            expected=mode is Mode.ONCE,
                        )
                    if text and not command and time.monotonic() < triggered_until:
                        command = text
                if command is None and not text:
                    continue
                if command:
                    triggered_until = 0.0
                    start = find_dictation(command)
                    if start and self._events.dictate(start):
                        # The microphone stays on, so the first words aren't missed.
                        self._dictate(stop, blocks, microphone)
                        return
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

    def _dictate(self, stop, blocks, microphone) -> None:
        held = ""  # a lone "Arc", until it is clear whether "stop" follows
        deadline = time.monotonic() + DICTATION_SECONDS
        for utterances, speaking in self._hear(stop, blocks, microphone):
            for samples in utterances:
                text = self._recognizer.transcribe(samples).strip()
                if stop.is_set():
                    return
                if not text:
                    continue
                if held and is_stop(text):
                    return
                if is_lone_arc(text):
                    held = f"{held} {self._as_said(text, samples, False)}".strip()
                    continue
                words, ended = split_stop(text)
                if not ended and self.taught and ends_like_stop(text) and find_taught(
                    text, samples, self.taught, self._recognizer.transcribe, expected=True
                ) is not None:
                    return
                if words:
                    words = self._as_said(words, samples, ended)
                    self._events.dictated(f"{held} {words}".strip())
                    held = ""
                if ended:
                    return
            if utterances or speaking:
                # After a lone "Arc", the "stop" may have been missed.
                wait = LONE_ARC_SECONDS if held else DICTATION_SECONDS
                deadline = time.monotonic() + wait
            elif time.monotonic() > deadline:
                return

    def _as_said(self, words: str, samples: np.ndarray, ended: bool) -> str:
        """Leaning towards "Arc" is right for commands, but turns a dictated "Hawk"
        into "Arc". So a text with "Arc" in it is heard once more without that."""
        if not has_arc(words):
            return words
        plain = self._recognizer.transcribe(samples, None).strip()
        return without_lean(words, plain) if ended else plain or words
