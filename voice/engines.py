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
    """Finds where speech starts and ends.

    The model notices speech a moment late, which cuts off a short first word such
    as "Arc". So every utterance also gets the sound from just before it.
    """

    LEAD = MIC_RATE * 6 // 10

    def __init__(self, model: Path) -> None:
        import sherpa_onnx

        config = sherpa_onnx.VadModelConfig(
            silero_vad=sherpa_onnx.SileroVadModelConfig(
                model=str(model), threshold=0.35, min_silence_duration=0.6,
                min_speech_duration=0.1, window_size=MIC_BLOCK, max_speech_duration=20,
            ),
            sample_rate=MIC_RATE,
        )
        self._vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
        self._clear()

    def _clear(self) -> None:
        self._recent = np.zeros(0, dtype=np.float32)  # enough for the longest utterance
        self._heard = 0  # samples so far, up to the end of _recent
        self._last_end = 0

    def feed(self, block: np.ndarray) -> list[np.ndarray]:
        self._vad.accept_waveform(block)
        self._recent = np.concatenate([self._recent, block])[-30 * MIC_RATE:]
        self._heard += len(block)
        utterances = []
        while not self._vad.empty():
            samples = np.array(self._vad.front.samples, dtype=np.float32)
            start = self._vad.front.start
            oldest = self._heard - len(self._recent)
            # Never reaches back into the utterance before this one.
            lead = max(start - self.LEAD, self._last_end, oldest)
            before = self._recent[lead - oldest:max(start - oldest, 0)]
            utterances.append(np.concatenate([before, samples]))
            self._last_end = start + len(samples)
            self._vad.pop()
        return utterances

    @property
    def speaking(self) -> bool:
        return self._vad.is_speech_detected()

    def reset(self) -> None:
        self._vad.reset()
        while not self._vad.empty():
            self._vad.pop()
        self._clear()


class ParakeetRecognizer:
    """Speech to text that leans towards hearing "Arc", which is otherwise often
    written as "Ark", "Art" or "or"."""

    LEAN = 3.0  # more than this turns ordinary words into "Arc"

    def __init__(self, folder: Path) -> None:
        import sherpa_onnx

        # Biasing needs the word pieces with a rank, which the model doesn't come with.
        pieces = (folder / "tokens.txt").read_text(encoding="utf-8").splitlines()
        vocabulary = folder / "pieces.vocab"
        vocabulary.write_text(
            "".join(f"{line.split()[0]}\t{-i}\n" for i, line in enumerate(pieces)),
            encoding="utf-8", newline="\n",
        )
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(folder / "encoder.int8.onnx"),
            decoder=str(folder / "decoder.int8.onnx"),
            joiner=str(folder / "joiner.int8.onnx"),
            tokens=str(folder / "tokens.txt"),
            num_threads=4,
            model_type="nemo_transducer",
            decoding_method="modified_beam_search",
            hotwords_score=self.LEAN,
            modeling_unit="bpe",
            bpe_vocab=str(vocabulary),
        )

    def transcribe(self, samples: np.ndarray, lean: float | None = LEAN) -> str:
        if lean is None:
            stream = self._recognizer.create_stream()
        else:
            # Listing the usual lean as well matters: a stronger one alone hears less.
            stream = self._recognizer.create_stream(hotwords=f"Arc :{lean}/Arc :{self.LEAN}")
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
