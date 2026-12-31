"""Learns how the user says "Arc", by comparing sounds instead of spellings.

Each take becomes a small pattern of how its sound changes over time. Dynamic time
warping then finds the best place for a pattern in new speech, whether it was said
faster or slower. The recordings themselves are never kept.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from config.settings import app_data_dir
from voice.audio import MIC_RATE

log = logging.getLogger(__name__)

TAKES = 5
MAX_TRIES = 12
ALIKE = 0.30  # two takes further apart than this are not the same word
USUAL = 0.13  # how far apart the takes of one person normally are

_HOP, _FRAME, _BINS = MIC_RATE // 100, MIC_RATE // 40, 512
_FILTERS, _SHAPE = 26, 12
_SHORTEST, _LONGEST = 8, 90  # frames of 10 ms
_FIRST = 110  # "Arc" has to start within this many frames, which include the lead-in
_SEARCHED = 5 * MIC_RATE // 2


def _filters() -> np.ndarray:
    """Turns a spectrum into the shape of the sound, as an ear would hear it."""
    def mel(hertz):
        return 2595 * np.log10(1 + hertz / 700)

    edges = 700 * (10 ** (np.linspace(mel(100), mel(7000), _FILTERS + 2) / 2595) - 1)
    low, middle, high = (edges[i:_FILTERS + i, None] for i in range(3))
    hertz = np.arange(_BINS // 2 + 1) * MIC_RATE / _BINS
    rising, falling = (hertz - low) / (middle - low), (high - hertz) / (high - middle)
    return np.maximum(0, np.minimum(rising, falling)).T


def _cosines() -> np.ndarray:
    steps = 2 * np.arange(_FILTERS) + 1
    return np.cos(np.pi * np.arange(1, _SHAPE + 1)[:, None] * steps / (2 * _FILTERS)).T


_MEL, _DCT, _WINDOW = _filters(), _cosines(), np.hamming(_FRAME)


def _describe(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """What each 10 ms sounds like, regardless of volume, and how loud it is."""
    sound = np.append(samples[:1], samples[1:] - 0.97 * samples[:-1])
    sound = np.pad(sound, (0, max(0, _FRAME - len(sound))))
    frames = np.lib.stride_tricks.sliding_window_view(sound, _FRAME)[::_HOP] * _WINDOW
    energy = (np.abs(np.fft.rfft(frames, _BINS)) ** 2) @ _MEL
    bands = np.log(energy + 1e-4 * energy.max() + 1e-10)
    shape = bands @ _DCT
    near = np.pad(shape, ((2, 2), (0, 0)), "edge")
    change = 0.3 * (near[3:-1] - near[1:-3] + 2 * (near[4:] - near[:-4]))
    both = np.hstack([shape, change])
    return both / (np.linalg.norm(both, axis=1, keepdims=True) + 1e-9), bands.mean(axis=1)


def _word(samples: np.ndarray) -> np.ndarray:
    """The part of a take between the silences."""
    shape, loudness = _describe(samples)
    quiet, loud = np.percentile(loudness, 10), loudness.max()
    if loud - quiet < 1:
        return shape[:0]  # nothing stands out from the background
    said = np.flatnonzero(loudness > quiet + 0.55 * (loud - quiet))
    return shape[max(said[0] - 3, 0):said[-1] + 4].astype(np.float32)


def _find(pattern: np.ndarray, speech: np.ndarray) -> tuple[float, int]:
    """How far the best match is from the pattern, and the frame where it ends."""
    costs = 1 - pattern @ speech.T
    count = costs.shape[1]
    earlier = np.full(count, np.inf)
    last = costs[0].copy()
    last[_FIRST:] = np.inf
    for i in range(1, len(pattern)):
        # From one frame to the next, at half to twice the speed.
        best = np.full(count, np.inf)
        best[1:] = np.minimum(last[:-1], earlier[:-1] + costs[i - 1, 1:])
        best[2:] = np.minimum(best[2:], last[:-2])
        earlier, last = last, best + costs[i]
    end = int(last.argmin())
    return float(last[end]) / len(pattern), end


@dataclass(frozen=True)
class Match:
    distance: float  # 0.13 is typical for the same word, 0.3 and up for other words
    end: int  # the sample where the word ends


class TaughtArc:
    """The user's own "Arc"."""

    def __init__(self, patterns: list[np.ndarray]) -> None:
        self.patterns = patterns
        spread = np.median([_nearest(patterns, i) for i in range(len(patterns))])
        # Someone who varies more, or has a noisy microphone, gets more room.
        self._scale = float(np.clip(spread / USUAL, 0.9, 1.3))

    def match(self, samples: np.ndarray) -> Match:
        speech = _describe(samples[:_SEARCHED])[0]
        found = sorted(_find(pattern, speech) for pattern in self.patterns)[:2]
        distance = float(np.mean([distance for distance, _ in found]))
        end = found[0][1] * _HOP + _FRAME
        return Match(distance / self._scale, min(end, len(samples)))


def _nearest(patterns: list[np.ndarray], index: int) -> float:
    """How far one take is from the two takes that are most like it."""
    others = [_find(p, patterns[index])[0] for i, p in enumerate(patterns) if i != index]
    return float(np.mean(sorted(others)[:2]))


class Lesson:
    """Collects takes until enough of them are clearly the same word."""

    def __init__(self) -> None:
        self._takes: list[np.ndarray] = []
        self._good: list[int] = []
        self._tries = 0

    @property
    def count(self) -> int:
        return len(self._good)

    @property
    def result(self) -> TaughtArc | None:
        return TaughtArc([self._takes[i] for i in self._good]) if self.count >= TAKES else None

    @property
    def failed(self) -> bool:
        return self._tries >= MAX_TRIES and self.count < TAKES

    def add(self, samples: np.ndarray) -> str:
        """Returns what was wrong with this take, or ""."""
        self._tries += 1
        word = _word(samples)
        if len(word) > _LONGEST:
            return "That was more than one word. Say only “Arc”."
        if len(word) < _SHORTEST:
            return "I could hardly hear that one. Say it again."
        before = self.count
        self._takes.append(word)
        # The largest group that sounds like one of the takes. That way, an odd first
        # take doesn't spoil the rest.
        groups = [
            [i for i, take in enumerate(self._takes) if _find(middle, take)[0] <= ALIKE]
            for middle in self._takes
        ]
        self._good = max(groups, key=len)[:TAKES]
        return "" if self.count > before else "That one sounded different. Say it again."


class TaughtStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or app_data_dir() / "my-arc.npz"

    def exists(self) -> bool:
        return self.path.is_file()

    def load(self) -> TaughtArc | None:
        try:
            with np.load(self.path, allow_pickle=False) as data:
                patterns = [data[name] for name in data.files]
        except FileNotFoundError:
            return None
        except Exception as exc:  # a damaged file can fail in many ways
            log.warning("Could not read how you say Arc: %s", exc)
            return None
        if len(patterns) != TAKES or not all(
            p.dtype == np.float32 and p.ndim == 2 and p.shape[1] == 2 * _SHAPE
            and _SHORTEST <= len(p) <= _LONGEST and np.isfinite(p).all()
            for p in patterns
        ):
            log.warning("Ignoring a damaged file with how you say Arc")
            return None
        return TaughtArc(patterns)

    def save(self, taught: TaughtArc) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        with temp.open("wb") as out:
            np.savez(out, *taught.patterns)
        os.replace(temp, self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)
