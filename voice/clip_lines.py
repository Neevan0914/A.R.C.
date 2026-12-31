"""What A.R.C. says after a clip, or for a reminder when its voice isn't loaded.

The lines are recorded in advance (tools/make_clip_lines.py), so that speaking them
during a game needs neither the AI nor the voice model.
"""

from __future__ import annotations

import random
import wave
from pathlib import Path

import numpy as np

from core import tone

FOLDER = Path(__file__).with_name("clip") / "lines"
SAVED = {
    # Perfect butler
    "certainly": "Certainly. Your clip is saved.",
    "pleasure": "With pleasure. It's saved.",
    "splendid": "Splendid. I've saved it for you.",
    "safely": "Very good. Your clip is safely stored.",
    # Dry wit, some of it for sarcastic too
    "good": "It wasn't that good, but sure.",
    "posterity": "Clipped. Posterity will be the judge.",
    "intentional": "Saved. I'll pretend that was intentional.",
    "short-film": "Got it. The highlight reel remains a short film.",
    "lighting": "Clipped. The lighting was nice, at least.",
    "critic": "Saved. Somewhere, a film critic just sighed.",
    "insist": "If you insist. It's saved.",
    "standards": "Saved. I have adjusted my standards accordingly.",
    "frame": "Done. Do have it framed.",
    "impressed": "Clipped. I'm almost impressed.",
    "evidence": "Very well. The evidence is preserved.",
    "luck": "Saved. We'll call it skill.",
    # Sarcastic
    "ambitious": "Clipped. An ambitious choice of highlight.",
    "internet": "Saved. I'm sure the internet will be kind.",
    "slow-motion": "Saved. It may look better in slow motion. Most accidents do.",
    # Merciless
    "warning": "Saved. Future generations may use it as a warning.",
    "sound-off": "Clipped. Best shared with the sound off. And the picture.",
    "tutorial": "Saved. A fine tutorial on what not to do.",
    "senses": "It's saved. You can always delete it when you come to your senses.",
    "bot": "Clipped. Somewhere, a training bot feels better about itself.",
    "brave": "Saved. What a brave use of disk space.",
    "enemies": "Got it. Your enemies will want a copy.",
}
_BY_LEVEL: tone.Lines = (
    ("certainly", "pleasure", "splendid", "safely"),
    ("good", "posterity", "intentional", "short-film", "lighting", "critic", "insist",
     "standards", "frame", "impressed", "evidence", "luck"),
    ("good", "short-film", "lighting", "critic", "standards", "luck", "ambitious", "internet",
     "slow-motion"),
    ("warning", "sound-off", "tutorial", "senses", "bot", "brave", "enemies"),
)
FAILED = {"failed": "I tried, but no clip was saved. Check that Instant Replay is on."}
DUE = {
    "reminder": "Pardon the interruption. One of your reminders is due.",
    "timer": "Pardon the interruption. Your timer is done.",
}
LINES = SAVED | FAILED | DUE
CHIME_RATE = 24000


def pick(last: str = "") -> str:
    """The key of a line for a saved clip, never the same one twice in a row."""
    return random.choice([key for key in tone.at_level(_BY_LEVEL) if key != last])


def chime(rate: int = CHIME_RATE) -> np.ndarray:
    """Two soft notes that say something is due."""
    notes = []
    for pitch, seconds in ((660, 0.22), (880, 0.6)):
        t = np.arange(int(rate * seconds)) / rate
        tone = np.sin(2 * np.pi * pitch * t) + 0.25 * np.sin(4 * np.pi * pitch * t)
        notes.append(tone * np.exp(-5 * t / seconds) * np.minimum(1, t / 0.01) * 0.25)
    return np.concatenate(notes).astype(np.float32)


def load(key: str) -> tuple[np.ndarray, int]:
    with wave.open(str(FOLDER / f"{key}.wav"), "rb") as file:
        samples = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2")
        return samples.astype(np.float32) / 32768, file.getframerate()
