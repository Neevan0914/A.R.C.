"""Developer tool: writes voice/clip/keywords.txt, the phrases the small listener knows.

    python -m pip install sentencepiece
    python tools/make_phrases.py BPE_MODEL

BPE_MODEL is bpe.model from the listener's model, which is Apache 2.0 and comes from
https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models
(sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01, the int8 files).
"""

import sys
from pathlib import Path

import sentencepiece

# What "Arc" is often mistaken for. Shorter words such as "or" caused false alarms.
ARC = ("ARC", "ARK", "ORC", "ORK", "OAK", "ART", "ARCH")
# The name the app gets for each phrase, and how the phrase can sound.
PHRASES = {"clip": ("CLIP THAT", "CLIP IT", "CLIPPED THAT", "CLICK THAT")}

if __name__ == "__main__":
    pieces = sentencepiece.SentencePieceProcessor(sys.argv[1])
    lines = [
        f"{' '.join(pieces.encode(f'{arc} {words}', out_type=str))} @{name}\n"
        for name, sounds in PHRASES.items() for arc in ARC for words in sounds
    ]
    target = Path(__file__).parent.parent / "voice" / "clip" / "keywords.txt"
    target.write_text("".join(lines), "utf-8", newline="\n")
