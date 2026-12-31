"""What A.R.C. says after a clip.

The lines are recorded in advance (tools/make_clip_lines.py), so that speaking them
during a game needs neither the AI nor the voice model.
"""

from __future__ import annotations

import random
import wave
from pathlib import Path

import numpy as np

FOLDER = Path(__file__).with_name("clip") / "lines"
SAVED = {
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
}
FAILED = {"failed": "I tried, but no clip was saved. Check that Instant Replay is on."}
LINES = SAVED | FAILED


def pick(last: str = "") -> str:
    """The key of a line for a saved clip, never the same one twice in a row."""
    return random.choice([key for key in SAVED if key != last])


def load(key: str) -> tuple[np.ndarray, int]:
    with wave.open(str(FOLDER / f"{key}.wav"), "rb") as file:
        samples = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2")
        return samples.astype(np.float32) / 32768, file.getframerate()
