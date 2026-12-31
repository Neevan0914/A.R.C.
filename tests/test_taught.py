import numpy as np
import pytest

from interface.status_ring import AIState
from interface.voice_controller import MicState
from ui_helpers import shown, wait_for
from voice.audio import MIC_RATE
from voice.taught import MAX_TRIES, TAKES, Lesson, Match, TaughtStore
from voice.trigger import find_taught


def word(*tones, seed=0, speed=1.0, silence=0.6):
    """A made-up word: a buzzing voice whose tone moves through `tones`."""
    rng = np.random.default_rng(seed)
    at = np.arange(int(0.3 * speed * MIC_RATE)) / MIC_RATE
    tone = np.interp(at / at[-1], np.linspace(0, 1, len(tones)), tones)
    phase = 2 * np.pi * np.cumsum(tone) / MIC_RATE
    sound = 0.2 * (np.sin(phase) + 0.5 * np.sin(2.7 * phase)) * np.hanning(len(at)) ** 0.3
    quiet = np.zeros(int(silence * MIC_RATE))
    sound = np.concatenate([quiet, sound, quiet])
    return (sound + rng.normal(0, 0.002, len(sound))).astype(np.float32)


def arc(seed=0, speed=1.0):
    return word(700, 1100, 1600, seed=seed, speed=speed)


def other(seed=0):
    return word(2500, 900, 300, seed=seed)


def learn(*takes):
    lesson = Lesson()
    return lesson, [lesson.add(take) for take in takes]


@pytest.fixture(scope="module")
def taught():
    return learn(*(arc(i, 0.9 + i / 20) for i in range(TAKES)))[0].result


def test_the_taught_word_is_told_apart_from_another(taught):
    assert taught.match(arc(9, 1.1)).distance < 0.15
    assert taught.match(0.1 * arc(9)).distance < 0.15, "volume must not matter"
    assert taught.match(other(9)).distance > 0.25


def test_the_end_of_the_word_is_found_in_a_sentence(taught):
    sentence = np.concatenate([arc(9)[:-MIC_RATE // 2], other(9)[MIC_RATE // 2:]])
    match = taught.match(sentence)
    assert match.distance < 0.2
    assert abs(match.end / MIC_RATE - 0.9) < 0.1


def test_an_odd_first_take_does_not_spoil_the_lesson():
    lesson, problems = learn(other(), *(arc(i) for i in range(TAKES)))
    assert lesson.result and lesson.result.match(arc(9)).distance < 0.15
    lesson, problems = learn(arc(1), arc(2), other(), arc(3))
    assert "different" in problems[2] and lesson.count == 3 and not lesson.result


def test_takes_must_be_one_word():
    sentence = np.concatenate([arc(i)[MIC_RATE // 2:-MIC_RATE // 2] for i in range(4)])
    lesson, problems = learn(np.pad(sentence, MIC_RATE // 2))
    assert "more than one word" in problems[0] and lesson.count == 0


def test_silence_is_not_a_take():
    lesson, _ = learn(*[np.zeros(MIC_RATE, dtype=np.float32)] * MAX_TRIES)
    assert lesson.failed and lesson.result is None


def test_it_is_remembered(taught, tmp_path):
    store = TaughtStore(tmp_path / "new" / "my-arc.npz")
    assert store.load() is None and not store.exists()
    store.save(taught)
    assert store.load().match(arc(9)) == taught.match(arc(9))
    store.path.write_bytes(store.path.read_bytes()[:200])
    assert store.load() is None
    np.savez(store.path, *[np.full((20, 3), np.nan, np.float32)] * TAKES)
    assert store.load() is None
    store.delete()
    store.delete()
    assert not store.exists()


class Sounds:
    """A taught "Arc" at a fixed distance, ending at sample 5."""

    def __init__(self, distance):
        self.distance = distance

    def match(self, samples):
        return Match(self.distance, 5)


@pytest.mark.parametrize(("heard", "distance", "after", "always", "button"), [
    ("Walk, open Spotify.", 0.1, "", "open Spotify.", "open Spotify."),
    ("Walk, open Spotify.", 0.3, "", None, None),
    ("Octamag", 0.1, "", "", ""),
    ("Mom, what time is dinner?", 0.19, "", None, "what time is dinner?"),
    ("Mom, what time is dinner?", 0.1, "", "what time is dinner?", "what time is dinner?"),
    ("Book.", 0.18, "", None, ""),
    ("", 0.1, "", "", ""),
    ("Octel music now", 0.1, "Tell me a joke.", "Tell me a joke.", "Tell me a joke."),
    ("Walk to the shop.", 0.1, "to the shop.", None, "to the shop."),
    ("Open the door.", 0.1, "", None, None),
    ("Also open the window.", 0.1, "", None, "open the window."),
])
def test_what_counts_as_the_taught_word(heard, distance, after, always, button):
    def find(expected):
        return find_taught(heard, np.zeros(9), Sounds(distance), lambda rest: after,
                           expected=expected)

    assert find(False) == always
    assert find(True) == button


@pytest.fixture
def takes(fake_voice, monkeypatch):
    """Sounds that the detector will report, one at a time."""
    waiting = []
    plain = fake_voice.feed

    def feed(block):
        return [waiting.pop(0)] if waiting else plain(block)

    monkeypatch.setattr(fake_voice, "feed", feed, raising=False)
    return waiting


def test_teaching_in_the_window(app, window, takes):
    window.settings_button.click()
    panel, card = window.settings_panel, window.teach_card
    assert panel.forget_button.isHidden()
    panel.teach_button.click()
    wait_for(app, lambda: window.voice.mic is MicState.LEARNING)
    assert card.isVisible() and window.ring.state is AIState.LISTENING
    takes += [arc(0), arc(1), other()]
    wait_for(app, lambda: "different" in card.text.text())
    assert card.dots.count == 2
    takes += [arc(i) for i in range(2, TAKES)]
    wait_for(app, lambda: window.voice.mic is MicState.OFF)
    assert card.dots.count == TAKES and "Got it" in card.text.text()
    assert window.voice._listener.taught and window.voice.is_taught
    assert not panel.forget_button.isHidden()
    card.close_button.click()
    assert card.isHidden()
    panel.forget_button.click()
    assert not window.voice.is_taught and window.voice._listener.taught is None
    assert panel.forget_button.isHidden()


def test_a_taught_word_starts_a_command(app, window, takes, taught, fake_voice, monkeypatch):
    window.voice.prepare_voice()
    wait_for(app, lambda: window.voice._listener is not None)
    window.voice._listener.taught = taught
    monkeypatch.setattr(fake_voice, "transcribe", lambda *_: "Walk, tell me a joke.")
    window.conversation.mic_button.click()
    takes.append(arc(7))
    wait_for(app, lambda: shown(window))
    assert shown(window)[0] == ("user", "tell me a joke.")


@pytest.mark.parametrize("cancel", ["card", "mic", "message"])
def test_a_lesson_can_be_cancelled(app, window, cancel):
    window.voice.teach()
    wait_for(app, lambda: window.voice.mic is MicState.LEARNING)
    if cancel == "card":
        window.teach_card.close_button.click()
    elif cancel == "mic":
        window.conversation.mic_button.click()
    else:
        window.voice.begin_reply()
    assert window.voice.mic is MicState.OFF and window.teach_card.isHidden()
    assert not window.voice.is_taught


def test_silence_ends_the_lesson_and_always_listening_goes_on(app, window, monkeypatch):
    import dataclasses

    monkeypatch.setattr("voice.listener.LESSON_SECONDS", -1.0)
    window._save_settings(dataclasses.replace(window.settings, always_listen=True))
    wait_for(app, lambda: window.voice.mic is MicState.ALWAYS)
    window.voice.teach()
    wait_for(app, lambda: "didn't hear" in window.teach_card.text.text())
    wait_for(app, lambda: window.voice.mic is MicState.ALWAYS)
    assert window.teach_card.isVisible() and not window.teach_card.again_button.isHidden()
