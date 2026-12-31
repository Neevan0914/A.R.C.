"""Connects the microphone and the voice to the interface.

Audio and speech models run on their own threads. Everything they report
reaches the interface as Qt signals.
"""

from __future__ import annotations

import logging
import re
import threading
from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import Future
from enum import Enum

import numpy as np
from PySide6.QtCore import QObject, Signal

from utils.async_runner import AsyncRunner
from utils.memory import release_unused_memory
from voice import clip_lines
from voice.audio import AudioError, Microphone, Player
from voice.dictation import Start
from voice.engines import Engines, load_engines
from voice.listener import Listener, ListenerEvents, Mode
from voice.model_store import ModelError, ModelStore
from voice.speaker import Speaker, SpeakerEvents, Synthesizer
from voice.spoken_text import SentenceStream
from voice.taught import TaughtStore

log = logging.getLogger(__name__)


class MicState(Enum):
    OFF = "Microphone off"
    PREPARING = "Getting the microphone ready"
    ONCE = "Listening"
    ALWAYS = "Listening for “Arc”"
    LEARNING = "Learning “Arc”"
    DICTATING = "Typing what you say"


_STATES = {
    Mode.ONCE: MicState.ONCE, Mode.ALWAYS: MicState.ALWAYS, Mode.LEARN: MicState.LEARNING,
    Mode.DICTATE: MicState.DICTATING,
}


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


class VoiceController(QObject):
    mic_changed = Signal(object)  # MicState
    levels = Signal(list)
    hearing = Signal(bool)
    triggered = Signal()
    command = Signal(str)
    dictation_started = Signal(object)  # Start; ends when mic changes
    dictated = Signal(str)  # words to type
    ignored = Signal(str)  # only after the mic button, never when always listening
    speaking = Signal(bool)
    failed = Signal(str)
    setup_needed = Signal(int)  # download size in bytes
    lesson_progress = Signal(int, str)  # good takes so far, and what was wrong with the last
    lesson_finished = Signal(str)  # with an error or ""; not sent when it was cancelled
    download_progress = Signal(float)  # 0 to 1
    download_finished = Signal(bool)

    _engines_loaded = Signal(object)  # Engines, or None when loading failed
    _listener_stopped = Signal(object, str)
    _dictation_heard = Signal(object, object)

    def __init__(
        self, store: ModelStore | None = None,
        load: Callable[..., Engines] = load_engines,
        microphone=Microphone, player=Player, taught: TaughtStore | None = None,
    ) -> None:
        super().__init__()
        self._store = store or ModelStore()
        self._taught = taught or TaughtStore()
        self._load, self._microphone, self._player = load, microphone, player
        self._runner = AsyncRunner()
        self._download: Future | None = None
        self._loading = False
        self._listener: Listener | None = None
        self._speaker: Speaker | None = None
        self._sentences: SentenceStream | None = None
        self._pending: list[Callable[[], None]] = []
        self._recent: deque[str] = deque(maxlen=12)  # what was said aloud lately
        self._always = False
        self._mic = MicState.OFF
        self._closed = False
        self._released = False  # while the speech models should stay out of memory
        self._line_player = None  # plays a recorded line
        self._line_thread: threading.Thread | None = None
        self._synthesizer: Synthesizer | None = None
        self._ready_made: dict[str, tuple[np.ndarray, int]] = {}  # spoken before release()
        self._run: object | None = None
        self._engines_loaded.connect(self._on_engines)
        self._listener_stopped.connect(self._on_listener_stopped)
        self._dictation_heard.connect(self._on_dictation_heard)

    @property
    def mic(self) -> MicState:
        return self._mic

    # Microphone

    def press_mic(self) -> None:
        """The mic button: listen for one command, or cancel that."""
        self.interrupt()
        if self._mic not in (MicState.OFF, MicState.ALWAYS):
            self._pending.clear()
            self._stop_listening()
        else:
            self._when_ready(lambda: self._listen(Mode.ONCE))

    def teach(self) -> None:
        """Learn how the user says "Arc"."""
        self.interrupt()
        self._when_ready(lambda: self._listen(Mode.LEARN))

    def cancel_lesson(self) -> None:
        if self._mic is MicState.LEARNING:
            self._stop_listening()

    def dictate(self, start: Start) -> None:
        """Take everything that is said as text, until "Arc, stop" or a long silence."""
        def begin() -> None:
            self._listen(Mode.DICTATE)
            self.dictation_started.emit(start)

        self.interrupt()
        self._when_ready(begin)

    def stop_dictation(self) -> None:
        if self._mic is MicState.DICTATING:
            self._stop_listening()

    def _on_dictation_heard(self, run: object, start: Start) -> None:
        if run is not None and run is self._run:
            self._set_mic(MicState.DICTATING)
            self.dictation_started.emit(start)

    @property
    def is_taught(self) -> bool:
        return self._taught.exists()

    def forget(self) -> None:
        """Raises OSError when the file can't be deleted."""
        self._taught.delete()
        if self._listener:
            self._listener.taught = None

    def set_always(self, enabled: bool) -> None:
        self._always = enabled
        if enabled and self._mic is MicState.OFF:
            self._when_ready(self._resume)
        elif not enabled and self._mic is MicState.ALWAYS:
            self._stop_listening()

    def _resume(self) -> None:
        if self._always and self._mic in (MicState.OFF, MicState.PREPARING):
            self._listen(Mode.ALWAYS)
        elif self._mic is MicState.PREPARING:
            self._set_mic(MicState.OFF)

    def _listen(self, mode: Mode) -> None:
        self._listener.stop()
        self._set_mic(_STATES[mode])
        self._run = object()  # tells this run's end apart from an older one's
        self._listener.start(mode)

    def _stop_listening(self) -> None:
        self._run = None
        if self._listener:
            self._listener.stop()
        self._set_mic(MicState.OFF)
        self._resume()

    def _on_listener_stopped(self, run: object, error: str) -> None:
        if run is None or run is not self._run:
            return
        if self._mic is MicState.LEARNING:
            self.lesson_finished.emit(error or self._save_lesson())
            error = ""
        self._set_mic(MicState.OFF)
        if error:
            self._always = False  # Retrying on a broken microphone would only repeat it.
            self.failed.emit(error)
        else:
            self._resume()

    def _save_lesson(self) -> str:
        try:
            self._taught.save(self._listener.taught)
        except OSError as exc:
            log.error("Could not save how the user says Arc: %s", exc)
            return "I learned it, but couldn't save it, so I'll forget it when I close."
        return ""

    def _set_mic(self, state: MicState) -> None:
        if state is not self._mic:
            self._mic = state
            self.mic_changed.emit(state)

    # Speaking

    def begin_reply(self) -> None:
        self.cancel_lesson()  # or it would hear A.R.C. itself
        self.stop_dictation()
        self._sentences = SentenceStream()

    def feed(self, text: str) -> None:
        if self._sentences and self._speaker:
            self._say(self._sentences.feed(text))

    def end_reply(self) -> None:
        if self._sentences and self._speaker:
            self._say(self._sentences.finish())
            self._speaker.finish()
        self._sentences = None

    def interrupt(self) -> None:
        self._sentences = None
        player, self._line_player = self._line_player, None
        if player:
            player.stop()
        if self._speaker:
            self._speaker.interrupt()
            self.speaking.emit(False)

    def play_line(self, key: str) -> None:
        """Say a line that was recorded in advance. Needs no speech models."""
        self._play_recorded(lambda: [clip_lines.load(key)])

    def announce(self, text: str, line: str, may_load: bool) -> None:
        """Chime, then say `text`. Without the speech models, and when they may not be
        loaded, it is what was made ready before, or else the recorded `line`."""
        if self._speaker:
            self.cancel_lesson()
            self._speaker.play(clip_lines.chime(), clip_lines.CHIME_RATE)
            sentences = SentenceStream()
            self._say(sentences.feed(text) + sentences.finish())
            self._speaker.finish()
        elif may_load and not self._store.missing():
            self._when_ready(lambda: self.announce(text, line, False))
        else:
            ready = self._ready_made.pop(text, None)
            self._play_recorded(lambda: [
                (clip_lines.chime(), clip_lines.CHIME_RATE), ready or clip_lines.load(line)
            ])

    def chime(self) -> None:
        self._play_recorded(lambda: [(clip_lines.chime(), clip_lines.CHIME_RATE)])

    def _play_recorded(self, sounds: Callable[[], list[tuple[np.ndarray, int]]]) -> None:
        self._line_thread = threading.Thread(
            target=self._play_sounds, args=(sounds,), name="arc-line", daemon=True
        )
        self._line_thread.start()

    @property
    def playing(self) -> bool:
        """Whether a recorded line or a chime is being played."""
        return self._line_thread is not None and self._line_thread.is_alive()

    def _play_sounds(self, sounds: Callable[[], list[tuple[np.ndarray, int]]]) -> None:
        player = self._line_player = self._player(self.levels.emit)
        try:
            for samples, rate in sounds():
                player.play(samples, rate)
                # A stopped player is idle at once, so the next sound must not start.
                if not player.idle.wait(timeout=30) or self._line_player is not player:
                    break
        except (AudioError, OSError) as exc:
            log.warning("The line could not be played: %s", exc)
        finally:
            player.close()

    def release(self, keep: Iterable[str] = ()) -> None:
        """Stop listening and free the memory of the speech models. What is in `keep` is
        spoken into memory first, so that announce() can still say it."""
        self._released, self._always = True, False
        self._pending.clear()
        self.interrupt()
        self._stop_listening()
        if self._speaker:
            self._speaker.close()
            for text in keep:
                self._make_ready(text)
        self._speaker = self._listener = self._synthesizer = None
        release_unused_memory()

    def _make_ready(self, text: str) -> None:
        try:
            stream = SentenceStream()
            spoken = [
                self._synthesizer.speak(sentence, lambda: False)
                for sentence in stream.feed(text) + stream.finish()
            ]
            self._ready_made[text] = np.concatenate([s for s, _ in spoken]), spoken[0][1]
        except Exception:
            log.exception("A reminder could not be spoken ahead of time")

    def prepare_voice(self) -> None:
        """Load the models ahead of a spoken reply, or offer to download them."""
        self._when_ready(lambda: None)

    def _say(self, sentences: list[str]) -> None:
        for sentence in sentences:
            self._recent.append(sentence)
            self._speaker.say(sentence)

    def _is_echo(self, text: str) -> bool:
        """Whether the microphone only heard A.R.C.'s own voice."""
        if self._speaker is None or not self._recent:
            return False
        said, heard = set(_words(" ".join(self._recent))), _words(text)
        return len(heard) >= 3 and sum(w in said for w in heard) >= 0.8 * len(heard)

    # Models

    def download(self) -> None:
        if self._download is None or self._download.done():
            self._download = self._runner.submit(self._run_download())

    def cancel_download(self) -> None:
        if self._download:
            self._download.cancel()

    async def _run_download(self) -> None:
        last = -1.0

        def progress(done: int, total: int) -> None:
            nonlocal last
            fraction = done / total if total else 1.0
            if fraction - last >= 0.002 or fraction >= 1:
                last = fraction
                self.download_progress.emit(fraction)

        complete = False
        try:
            await self._store.download(progress)
            complete = True
        except ModelError as exc:
            self.failed.emit(str(exc))
        except Exception:
            log.exception("Model download failed")
            self.failed.emit("The download failed. Details are in arc.log.")
        finally:
            self.download_finished.emit(complete)

    def _when_ready(self, action: Callable[[], None]) -> None:
        """Run `action` once the speech models are loaded."""
        self._released = False
        if self._speaker:
            action()
            return
        missing = self._store.missing()
        if missing:
            self.setup_needed.emit(sum(file.size for file in missing))
            return
        self._pending.append(action)
        self._set_mic(MicState.PREPARING)
        if not self._loading:
            self._loading = True
            threading.Thread(target=self._load_engines, name="arc-models", daemon=True).start()

    def _load_engines(self) -> None:
        try:
            engines = self._load(self._store.folder)
        except Exception:
            log.exception("Loading the speech models failed")
            engines = None
        if not self._closed:
            self._engines_loaded.emit(engines)

    def _on_engines(self, engines: Engines | None) -> None:
        self._loading = False
        pending, self._pending = self._pending, []
        if self._closed or self._released:
            return
        if engines is None:
            self._set_mic(MicState.OFF)
            self.failed.emit("The speech models could not be loaded. Details are in arc.log.")
            return
        self._ready_made.clear()
        self._synthesizer = engines.synthesizer
        self._speaker = Speaker(
            engines.synthesizer,
            SpeakerEvents(
                self.levels.emit, lambda: self.speaking.emit(True), self._on_spoken
            ),
            self._player,
        )
        self._listener = Listener(
            engines.detector, engines.recognizer,
            ListenerEvents(
                levels=self.levels.emit,
                hearing=self.hearing.emit,
                triggered=self.triggered.emit,
                command=self._on_command,
                ignored=self._on_ignored,
                stopped=lambda error: self._listener_stopped.emit(self._run, error),
                taken=self.lesson_progress.emit,
                dictate=self._on_dictate,
                dictated=self.dictated.emit,
            ),
            self._microphone, self._taught.load(),
        )
        for action in pending:
            action()
        if self._mic is MicState.PREPARING:
            self._set_mic(MicState.OFF)
            self._resume()

    # These three run on the listening thread. Signals carry them to the interface.

    def _on_command(self, text: str) -> None:
        if self._is_echo(text) and self._mic is MicState.ALWAYS:
            return
        self.command.emit(text)

    def _on_dictate(self, start: Start) -> bool:
        if self._is_echo(start.said) and self._mic is MicState.ALWAYS:
            return False
        self._dictation_heard.emit(self._run, start)
        return True

    def _on_ignored(self, text: str) -> None:
        if self._mic is MicState.ONCE:
            self.ignored.emit(text)

    def _on_spoken(self, error: str) -> None:
        self.speaking.emit(False)
        if error:
            self.failed.emit(error)

    def shutdown(self) -> None:
        self._closed = True
        self._run = None
        if self._listener:
            self._listener.stop()
        if self._speaker:
            self._speaker.close()
        self._runner.stop()
