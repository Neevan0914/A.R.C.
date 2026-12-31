"""The small listener for games. It only knows fixed phrases, such as "Arc, clip that".

It uses a 5 MB model instead of the full speech models, which take about 1 GB of
memory, so that it can stay on beside a demanding game. To add a phrase, use
tools/make_phrases.py.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import numpy as np

from voice.audio import MIC_BLOCK, MIC_RATE, AudioError, Microphone

log = logging.getLogger(__name__)

FOLDER = Path(__file__).with_name("clip")
PAUSE_SECONDS = 3.0  # one request must not count twice


class Spotter(Protocol):
    def feed(self, block: np.ndarray) -> str:
        """Take one block of sound. Returns the name of a phrase that was just said, or ""."""


class ClipSpotter:
    """keywords.txt also lists what "Arc" is often mistaken for, such as "oak"."""

    LOUDNESS, MAX_GAIN = 0.1, 20.0

    def __init__(self, folder: Path = FOLDER) -> None:
        import sherpa_onnx

        self._spotter = sherpa_onnx.KeywordSpotter(
            tokens=str(folder / "tokens.txt"),
            encoder=str(folder / "encoder.onnx"),
            decoder=str(folder / "decoder.onnx"),
            joiner=str(folder / "joiner.onnx"),
            keywords_file=str(folder / "keywords.txt"),
            num_threads=1,
            max_active_paths=8,
            keywords_score=2.5,
            keywords_threshold=0.05,
        )
        self._stream = self._spotter.create_stream()
        self._level = 0.02

    def feed(self, block: np.ndarray) -> str:
        # Quiet microphones are common, and the model misses quiet speech.
        loudness = float(np.sqrt(np.mean(block**2)))
        self._level = max(loudness, self._level * 0.995, 0.003)
        gain = min(self.LOUDNESS / self._level, self.MAX_GAIN)
        self._stream.accept_waveform(MIC_RATE, np.clip(block * gain, -1, 1))
        heard = ""
        while self._spotter.is_ready(self._stream):
            self._spotter.decode_stream(self._stream)
            if name := self._spotter.get_result(self._stream):
                heard = name.strip().lstrip("@")
                self._spotter.reset_stream(self._stream)
        return heard


class ClipListener:
    """Runs on its own thread. `heard` and `failed` are called from there."""

    def __init__(
        self, heard: Callable[[str], None], failed: Callable[[str], None],
        microphone=Microphone, spotter: Callable[[], Spotter] = ClipSpotter,
    ) -> None:
        self._heard, self._failed = heard, failed
        self._make_microphone, self._make_spotter = microphone, spotter
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        self.stop()
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(self._stop,), name="arc-clip-listener", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread:
            thread.join(timeout=5)

    def _run(self, stop: threading.Event) -> None:
        blocks: queue.Queue[np.ndarray] = queue.Queue(maxsize=5 * MIC_RATE // MIC_BLOCK)

        def receive(block: np.ndarray) -> None:
            try:
                blocks.put_nowait(block)
            except queue.Full:
                pass  # the game needs the processor more

        microphone = self._make_microphone(receive)
        try:
            spotter = self._make_spotter()
            microphone.start()
            ignore_until = 0.0
            while not stop.is_set():
                try:
                    block = blocks.get(timeout=1.0)
                except queue.Empty:
                    if not microphone.active:
                        raise AudioError("The microphone was disconnected.") from None
                    continue
                name = spotter.feed(block)
                if name and time.monotonic() >= ignore_until:
                    ignore_until = time.monotonic() + PAUSE_SECONDS
                    self._heard(name)
        except AudioError as exc:
            self._failed(str(exc))
        except Exception:
            log.exception("Listening for clips failed")
            self._failed("Listening stopped because something went wrong. See arc.log.")
        finally:
            microphone.stop()
