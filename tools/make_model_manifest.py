"""Developer tool: writes voice/models.json, the pinned list of speech model files.

Usage: python tools/make_model_manifest.py FOLDER
Downloads every file into FOLDER, laid out as the app expects, and records the
size and SHA-256 of each. Only needed to change or update a speech model.
"""

from __future__ import annotations

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).parent.parent
PARAKEET = (
    "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8",
    "c71fb9dd741f3f98f5149db796c59affd29341f3",
)
SUPERTONIC = (
    "csukuangfj2/sherpa-onnx-supertonic-3-tts-int8-2026-05-11",
    "cca5a0e6c96e1d2c720986bf7e75fcc81dee3ae4",
)
SILERO = ("csukuangfj/vad", "fba88cd2e921609e7675c3aaf51e0b9b295da4bc")
FILES = [
    (SILERO, "silero_vad.onnx", "vad/silero_vad.onnx"),
    *((PARAKEET, name, f"asr/{name}") for name in (
        "encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt",
    )),
    *((SUPERTONIC, name, f"tts/{name}") for name in (
        "duration_predictor.int8.onnx", "text_encoder.int8.onnx",
        "vector_estimator.int8.onnx", "vocoder.int8.onnx", "tts.json",
        "unicode_indexer.bin", "voice.bin", "LICENSE",
    )),
]


def fetch(entry: tuple) -> dict:
    (repo, revision), source, path = entry
    url = f"https://huggingface.co/{repo}/resolve/{revision}/{source}"
    target = Path(sys.argv[1]) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
        response.raise_for_status()
        with target.open("wb") as out:
            for chunk in response.iter_bytes(1 << 20):
                out.write(chunk)
                digest.update(chunk)
                size += len(chunk)
    return {"path": path, "url": url, "size": size, "sha256": digest.hexdigest()}


if __name__ == "__main__":
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(fetch, FILES))
    manifest = ROOT / "voice" / "models.json"
    manifest.write_text(json.dumps({"files": rows}, indent=2) + "\n", "utf-8")
    print(f"{len(rows)} files, {sum(r['size'] for r in rows) / 1e6:.0f} MB")
