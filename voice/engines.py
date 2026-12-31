"""The local speech engines, all running on the CPU through sherpa-onnx.

The CPU is a deliberate choice: the graphics memory is left to the AI model.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from voice.audio import MIC_BLOCK, MIC_RATE
from voice.listener import Recognizer, SpeechDetector
from voice.speaker import Synthesizer


class SileroDetector:
    def __init__(self, model: Path) -> None:
        import sherpa_onnx

        config = sherpa_onnx.VadModelConfig(
            silero_vad=sherpa_onnx.SileroVadModelConfig(
                model=str(model), threshold=0.5, min_silence_duration=0.6,
                min_speech_duration=0.2, window_size=MIC_BLOCK, max_speech_duration=20,
            ),
            sample_rate=MIC_RATE,
        )
        self._vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)

    def feed(self, block: np.ndarray) -> list[np.ndarray]:
        self._vad.accept_waveform(block)
        utterances = []
        while not self._vad.empty():
            utterances.append(np.array(self._vad.front.samples, dtype=np.float32))
            self._vad.pop()
        return utterances

    @property
    def speaking(self) -> bool:
        return self._vad.is_speech_detected()

    def reset(self) -> None:
        self._vad.reset()
        while not self._vad.empty():
            self._vad.pop()


class ParakeetRecognizer:
    def __init__(self, folder: Path) -> None:
        import sherpa_onnx

        self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(folder / "encoder.int8.onnx"),
            decoder=str(folder / "decoder.int8.onnx"),
            joiner=str(folder / "joiner.int8.onnx"),
            tokens=str(folder / "tokens.txt"),
            num_threads=4,
            model_type="nemo_transducer",
        )

    def transcribe(self, samples: np.ndarray) -> str:
        stream = self._recognizer.create_stream()
        # A little silence keeps the first and last words from being cut off.
        quiet = np.zeros(MIC_RATE // 4, dtype=np.float32)
        stream.accept_waveform(MIC_RATE, np.concatenate([quiet, samples, quiet]))
        self._recognizer.decode_stream(stream)
        return stream.result.text


class SupertonicVoice:
    """Works on letters rather than a word list, so it can say names like Spotify."""

    def __init__(self, folder: Path, speaker: int = 5) -> None:
        import sherpa_onnx

        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                supertonic=sherpa_onnx.OfflineTtsSupertonicModelConfig(
                    duration_predictor=str(folder / "duration_predictor.int8.onnx"),
                    text_encoder=str(folder / "text_encoder.int8.onnx"),
                    vector_estimator=str(folder / "vector_estimator.int8.onnx"),
                    vocoder=str(folder / "vocoder.int8.onnx"),
                    tts_json=str(folder / "tts.json"),
                    unicode_indexer=str(folder / "unicode_indexer.bin"),
                    voice_style=str(folder / "voice.bin"),
                ),
                num_threads=4,
            ),
        )
        if not config.validate():
            raise RuntimeError("The voice model files are not complete")
        self._tts = sherpa_onnx.OfflineTts(config)
        self._options = sherpa_onnx.GenerationConfig()
        self._options.sid = speaker
        self._options.num_steps = 8
        self._options.extra["lang"] = "en"

    def speak(self, text: str, cancelled: Callable[[], bool]) -> tuple[np.ndarray, int]:
        audio = self._tts.generate(
            text, self._options, callback=lambda *_: 0 if cancelled() else 1
        )
        return np.array(audio.samples, dtype=np.float32), audio.sample_rate


@dataclass(frozen=True)
class Engines:
    detector: SpeechDetector
    recognizer: Recognizer
    synthesizer: Synthesizer


def load_engines(folder: Path) -> Engines:
    """Takes a few seconds, so call it from a background thread."""
    return Engines(
        SileroDetector(folder / "vad" / "silero_vad.onnx"),
        ParakeetRecognizer(folder / "asr"),
        SupertonicVoice(folder / "tts"),
    )
