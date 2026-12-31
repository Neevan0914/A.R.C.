"""Microphone input and speaker output."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable

import numpy as np

MIC_RATE = 16_000
MIC_BLOCK = 512  # 32 ms, the block size the voice detector expects
BANDS = 24


class AudioError(Exception):
    """A sound device problem, with a message that can be shown to the user."""


def _sounddevice():
    try:
        import sounddevice
    except (ImportError, OSError) as exc:
        raise AudioError("The audio library could not be loaded.") from exc
    return sounddevice


def spectrum(samples: np.ndarray, rate: int) -> list[float]:
    """How strong each frequency band is, from 0 to 1, for the visualizer."""
    if len(samples) < 64:
        return [0.0] * BANDS
    power = np.abs(np.fft.rfft(samples * np.hanning(len(samples)))) / len(samples)
    frequencies = np.fft.rfftfreq(len(samples), 1 / rate)
    edges = np.geomspace(90, 6000, BANDS + 1)
    levels = []
    for low, high in zip(edges, edges[1:]):
        inside = (frequencies >= low) & (frequencies < high)
        # The lowest bands can be narrower than one step, so use the nearest one.
        value = power[inside].max() if inside.any() else np.interp(low, frequencies, power)
        decibels = 20 * np.log10(value + 1e-9)
        levels.append(float(np.clip((decibels + 75) / 50, 0, 1)))
    return levels


class Microphone:
    """Calls `on_block` with 32 ms of 16 kHz mono audio, on an audio thread."""

    def __init__(self, on_block: Callable[[np.ndarray], None]) -> None:
        self._on_block = on_block
        self._stream = None

    def start(self) -> None:
        sounddevice = _sounddevice()
        try:
            self._stream = sounddevice.InputStream(
                samplerate=MIC_RATE, blocksize=MIC_BLOCK, channels=1, dtype="float32",
                callback=lambda data, *_: self._on_block(data[:, 0].copy()),
            )
            self._stream.start()
        except (sounddevice.PortAudioError, ValueError) as exc:
            self._stream = None
            raise AudioError(
                "The microphone could not be opened. Check that one is connected, and that "
                "Windows Settings > Privacy & security > Microphone lets desktop apps use it."
            ) from exc

    @property
    def active(self) -> bool:
        return self._stream is not None and self._stream.active

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.close()


class Player:
    """Plays queued audio. stop() silences it within one audio block."""

    def __init__(self, on_levels: Callable[[list[float]], None]) -> None:
        self._on_levels = on_levels
        self._queue: deque[np.ndarray] = deque()
        self._lock = threading.Lock()
        self._stream = None
        self._rate = 0
        self.idle = threading.Event()
        self.idle.set()

    def play(self, samples: np.ndarray, rate: int) -> None:
        if self._stream is None or rate != self._rate or not self._stream.active:
            self._open(rate)
        with self._lock:
            self._queue.append(np.asarray(samples, dtype=np.float32))
            self.idle.clear()

    def _open(self, rate: int) -> None:
        self.close()
        sounddevice = _sounddevice()
        try:
            self._stream = sounddevice.OutputStream(
                samplerate=rate, blocksize=rate // 30, channels=1, dtype="float32",
                callback=lambda out, *_: self._fill(out[:, 0]),
            )
            self._stream.start()
        except (sounddevice.PortAudioError, ValueError) as exc:
            self._stream = None
            raise AudioError("The speakers could not be opened.") from exc
        self._rate = rate

    def _fill(self, out: np.ndarray) -> None:
        filled = 0
        with self._lock:
            while filled < len(out) and self._queue:
                block = self._queue.popleft()
                count = min(len(block), len(out) - filled)
                out[filled:filled + count] = block[:count]
                filled += count
                if count < len(block):
                    self._queue.appendleft(block[count:])
            was_playing = not self.idle.is_set()
            if not filled:
                self.idle.set()
        out[filled:] = 0
        if filled or was_playing:
            self._on_levels(spectrum(out, self._rate))

    def stop(self) -> None:
        with self._lock:
            self._queue.clear()
            self.idle.set()

    def close(self) -> None:
        self.stop()
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.close()
