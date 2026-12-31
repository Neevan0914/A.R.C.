import asyncio
import hashlib
import threading
import time

import httpx
import numpy as np
import pytest

from voice.audio import BANDS, MIC_BLOCK, MIC_RATE, AudioError, spectrum
from voice.listener import Listener, ListenerEvents, Mode
from voice.model_store import ModelError, ModelFile, ModelStore
from voice.speaker import Speaker, SpeakerEvents
from voice.spoken_text import SentenceStream
from voice.trigger import find_command


@pytest.mark.parametrize(("heard", "command"), [
    ("Arc, open Spotify.", "open Spotify."),
    ("ark what's my battery", "what's my battery"),
    ("Hey Arc. Pause the music", "Pause the music"),
    ("A.R.C., close it", "close it"),
    ("Arch, open Notepad", "open Notepad"),
    ("That's fine. Arc, turn it up.", "turn it up."),
    ("Arc.", ""),
    ("Hayark.", ""),
    ("Park", ""),
    ("Park the car over there.", None),
    ("Open Spotify.", None),
    ("I use the Arc browser", None),
    ("Arch Linux is nice", None),
    ("Architecture is fun", None),
    ("Arctic foxes are white", None),
    ("Art is hard", None),
    ("Orc, turn it up", "turn it up"),
    ("Arcopen Spotify", "open Spotify"),
    ("Arcade Arcade Arc.", ""),
    ("Or open Spotify", None),
    ("", None),
])
def test_trigger(heard, command):
    assert find_command(heard) == command


@pytest.mark.parametrize(("heard", "command"), [
    ("Or open Spotify.", "open Spotify."),
    ("Oak, what time is it?", "what time is it?"),
    ("Or.", ""),
    ("Open Spotify.", None),
    ("Orange juice", None),
])
def test_close_words_count_after_the_mic_button(heard, command):
    assert find_command(heard, expected=True) == command


@pytest.mark.parametrize(("heard", "second_listen", "command"), [
    ("Or open Spotify.", True, "open Spotify."),
    ("Or open Spotify.", False, None),
    ("Oak, what's my battery?", True, "what's my battery?"),
    ("Or we could go later.", True, None),  # no request follows
    ("Mark said he is late.", True, None),
    ("Or.", True, None),
])
def test_close_words_need_a_second_listen_when_always_on(heard, second_listen, command):
    assert find_command(heard, check=lambda lean: second_listen) == command


def spoken(text, size=3):
    stream, out = SentenceStream(), []
    for start in range(0, len(text), size):
        out += stream.feed(text[start:start + size])
    return out + stream.finish()


def test_sentences_are_ready_before_the_reply_ends():
    stream = SentenceStream()
    assert stream.feed("Opening Spotify now. And th") == ["Opening Spotify now."]
    assert stream.finish() == ["And th"]


def test_markdown_is_not_read_aloud():
    text = ("# Plan\n\n1. **Pick** a folder, e.g. Downloads.\n- See [the docs](https://x.io/a)\n\n"
            "```python\nprint('secret. code')\n```\nDone! I'm A.R.C. 🎉")
    for size in (1, 3, 1000):
        result = spoken(text, size)
        assert result == [
            "Plan", "Pick a folder, e.g. Downloads.", "See the docs",
            "The code is in the chat.", "Done! I'm Arc",
        ], size


class FakeMic:
    """Plays a script: each item is one block, with the text spoken in it."""

    script: list = []

    def __init__(self, on_block):
        self._on_block = on_block
        self.active = True

    def start(self):
        if self.script == "broken":
            raise AudioError("no microphone")
        for item in self.script:
            self._on_block(np.full(MIC_BLOCK, item, dtype=np.float32))

    def stop(self):
        self.active = False


class FakeEars:
    """Detector and recognizer in one: block value N is the N-th phrase. A pair holds
    the usual and the neutral hearing of the same speech."""

    speaking = False

    def __init__(self, *phrases):
        self.phrases = phrases

    def reset(self):
        pass

    def feed(self, block):
        return [block] if block[0] > 0 else []

    def transcribe(self, samples, lean=3.0):
        phrase = self.phrases[int(samples[0]) - 1]
        return phrase if isinstance(phrase, str) else phrase[lean is None]


def listen(script, phrases, mode=Mode.ONCE, until=lambda log: log and log[-1][0] == "stopped"):
    log = []

    def note(name):
        return lambda *args: log.append((name, *args))

    events = ListenerEvents(lambda _: None, lambda _: None, note("triggered"),
                            note("command"), note("ignored"), note("stopped"), note("taken"))
    mic = type("Mic", (FakeMic,), {"script": script})
    listener = Listener(FakeEars(*phrases), FakeEars(*phrases), events, mic)
    listener.start(mode)
    deadline = time.monotonic() + 5
    while not until(log):
        assert time.monotonic() < deadline, log
        time.sleep(0.005)
    listener.stop()
    return log


def test_button_takes_one_command():
    log = listen([0, 1, 2], ["Arc, open Spotify", "Arc, close it"])
    assert log == [("command", "open Spotify"), ("stopped", "")]


def test_button_ignores_speech_without_the_trigger():
    assert listen([1], ["Open Spotify"]) == [("ignored", "Open Spotify"), ("stopped", "")]


def test_command_can_follow_a_pause():
    log = listen([1, 0, 2], ["Arc.", "Open Spotify"])
    assert log == [("triggered",), ("command", "Open Spotify"), ("stopped", "")]


def test_always_mode_keeps_listening():
    log = listen([1, 2, 3], ["Arc, one", "just talking", "Arc, two"], Mode.ALWAYS,
                 until=lambda log: len(log) == 3)
    assert log[:3] == [("command", "one"), ("ignored", "just talking"), ("command", "two")]
    assert log[-1] == ("stopped", "")


def test_button_gives_up_in_silence(monkeypatch):
    monkeypatch.setattr("voice.listener.NO_SPEECH_SECONDS", -1.0)
    assert listen([0], []) == [("stopped", "")]


def test_missing_microphone_is_reported():
    assert listen("broken", []) == [("stopped", "no microphone")]


class FakePlayer:
    def __init__(self, on_levels):
        self.played, self.idle = [], threading.Event()
        self.idle.set()

    def play(self, samples, rate):
        self.played.append(int(samples[0]))
        self.idle.clear()

    def stop(self):
        self.idle.set()

    close = stop


class FakeVoice:
    def speak(self, text, cancelled):
        if text == "bad":
            raise AudioError("no speakers")
        return np.array([len(text)]), 16000


@pytest.fixture
def speaker():
    log = []
    events = SpeakerEvents(lambda _: None, lambda: log.append("started"),
                           lambda error: log.append(("finished", error)))
    speaker = Speaker(FakeVoice(), events, FakePlayer)
    speaker.log = log
    yield speaker
    speaker.close()


def until(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def test_reply_is_spoken_in_order(speaker):
    for text in ("a", "bb", "ccc"):
        speaker.say(text)
    speaker.finish()
    until(lambda: len(speaker._player.played) == 3)
    assert speaker._player.played == [1, 2, 3] and speaker.log == ["started"]
    speaker._player.idle.set()
    until(lambda: speaker.log == ["started", ("finished", "")])


def test_interrupt_silences_and_the_next_reply_still_speaks(speaker):
    speaker.say("a")
    until(lambda: speaker._player.played == [1])
    speaker.interrupt()
    assert speaker._player.idle.is_set()
    speaker.say("new one")
    until(lambda: speaker._player.played == [1, 7])
    assert speaker.log == ["started", ("finished", ""), "started"]


def test_speaker_error_is_reported_once(speaker):
    speaker.say("bad")
    speaker.say("a")
    speaker.finish()
    until(lambda: speaker.log == [("finished", "no speakers")])


def test_spectrum_shows_real_sound():
    time_axis = np.arange(MIC_BLOCK) / MIC_RATE
    assert max(spectrum(np.zeros(MIC_BLOCK), MIC_RATE)) == 0
    low = spectrum(0.5 * np.sin(2 * np.pi * 200 * time_axis), MIC_RATE)
    high = spectrum(0.5 * np.sin(2 * np.pi * 3000 * time_axis), MIC_RATE)
    assert len(low) == BANDS and np.argmax(low) < 8 < 16 < np.argmax(high)


def store(folder, body=b"model data", served=None, status=200):
    file = ModelFile("asr/model.onnx", "https://models.test/m", len(body),
                     hashlib.sha256(body).hexdigest())
    transport = httpx.MockTransport(
        lambda _: httpx.Response(status, content=body if served is None else served)
    )
    return ModelStore(folder, [file], lambda: httpx.AsyncClient(transport=transport))


def test_models_download_once(tmp_path):
    models, seen = store(tmp_path), []
    assert models.missing()
    asyncio.run(models.download(lambda done, total: seen.append((done, total))))
    assert not models.missing() and seen[-1] == (10, 10)


@pytest.mark.parametrize("problem", [{"served": b"model dat!"}, {"status": 404}])
def test_bad_downloads_are_not_kept(tmp_path, problem):
    models = store(tmp_path, **problem)
    with pytest.raises(ModelError):
        asyncio.run(models.download(lambda *_: None))
    assert models.missing() and not [p for p in tmp_path.rglob("*") if p.is_file()]


def test_manifest_is_pinned_and_complete():
    from voice.model_store import load_manifest

    files = load_manifest()
    assert {f.path.split("/")[0] for f in files} == {"asr", "tts", "vad"}
    for file in files:
        assert len(file.sha256) == 64 and file.size > 0
        assert "/resolve/main/" not in file.url, "a moving version would break checksums"


def test_speech_libraries_load():
    """Catches a missing or incompatible build, which only shows on the real system."""
    import sherpa_onnx
    import sounddevice

    options = sherpa_onnx.GenerationConfig()
    options.extra["lang"] = "en"
    assert sherpa_onnx.OfflineRecognizer and sounddevice.InputStream


def test_sound_from_just_before_speech_is_kept(monkeypatch):
    """The detector notices speech late, which used to cut off "Arc"."""
    import sherpa_onnx

    from voice.engines import SileroDetector

    class LateDetector:
        def __init__(self, *_, **__):
            self.found = []

        def accept_waveform(self, block):
            if block[0] == 99:  # reports blocks 40 to 98
                samples = np.repeat(np.arange(40, 99), MIC_BLOCK)
                self.found = [type("Segment", (), {"start": 40 * MIC_BLOCK, "samples": samples})]

        def empty(self):
            return not self.found

        @property
        def front(self):
            return self.found[0]

        def pop(self):
            self.found.pop()

    monkeypatch.setattr(sherpa_onnx, "VoiceActivityDetector", LateDetector)
    detector = SileroDetector("unused.onnx")
    heard = [u for i in range(100)
             for u in detector.feed(np.full(MIC_BLOCK, i, dtype=np.float32))]
    assert len(heard) == 1
    assert heard[0][-1] == 98
    assert len(heard[0]) == 59 * MIC_BLOCK + detector.LEAD
    assert np.all(np.diff(heard[0]) >= 0)


@pytest.mark.skipif("not __import__('voice.model_store', fromlist=['x']).models_dir().is_dir()",
                    reason="needs the downloaded speech models")
def test_real_speech_round_trip():
    from voice.engines import load_engines
    from voice.model_store import models_dir

    engines = load_engines(models_dir())
    samples, rate = engines.synthesizer.speak(
        "Arc, open Spotify and turn the volume up.", lambda: False
    )
    at = np.arange(0, len(samples) / rate, 1 / MIC_RATE)
    audio = np.interp(at, np.arange(len(samples)) / rate, samples).astype(np.float32)
    audio = np.concatenate([np.zeros(8000), audio, np.zeros(24000)]).astype(np.float32)
    utterances = [
        u for i in range(0, len(audio) - MIC_BLOCK, MIC_BLOCK)
        for u in engines.detector.feed(audio[i:i + MIC_BLOCK])
    ]
    heard = " ".join(engines.recognizer.transcribe(u) for u in utterances)
    assert "spotify" in engines.recognizer.transcribe(utterances[0], None).casefold()
    command = find_command(heard)
    assert command and "spotify" in command.casefold() and "volume" in command.casefold()
