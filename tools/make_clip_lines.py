"""Developer tool: records the lines in voice/clip_lines.py with A.R.C.'s own voice.

Usage: python tools/make_clip_lines.py MODELS_FOLDER
Run it after changing a line. MODELS_FOLDER is where A.R.C. keeps its speech models.
"""

import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))

from voice.clip_lines import FOLDER, LINES  # noqa: E402
from voice.engines import SupertonicVoice  # noqa: E402

if __name__ == "__main__":
    voice = SupertonicVoice(Path(sys.argv[1]) / "tts")
    FOLDER.mkdir(parents=True, exist_ok=True)
    for old in FOLDER.glob("*.wav"):
        old.unlink()
    for key, text in LINES.items():
        samples, rate = voice.speak(text, lambda: False)
        # Half the sample rate is plenty for speech, and half the size.
        half = samples[: len(samples) // 2 * 2].reshape(-1, 2).mean(axis=1)
        with wave.open(str(FOLDER / f"{key}.wav"), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(rate // 2)
            file.writeframes((np.clip(half, -1, 1) * 32767).astype("<i2").tobytes())
