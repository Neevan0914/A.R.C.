import dataclasses
import os
import sys
import time

import numpy as np
import pytest

from computer.clips import ClipSaver, is_clip_request
from core.tools import ToolBox, ToolError
from interface.voice_controller import MicState
from ui_helpers import send, shown, wait_for
from voice import clip_lines
from voice.audio import AudioError
from voice.clip_listener import ClipListener, ClipSpotter
from voice.trigger import find_command


@pytest.mark.parametrize("text", [
    "clip that", "Clip that!", "clip it please", "Clip.", "can you clip that for me?",
    "save the last 30 seconds", "clip the last fifteen seconds", "save that clip",
])
def test_clip_requests(text):
    assert is_clip_request(text)


@pytest.mark.parametrize("text", [
    "save that", "what is a paper clip?", "clip that video to ten seconds", "open Clipchamp",
    "find the clip from yesterday", "record that I owe Sam ten dollars",
])
def test_other_requests_go_to_the_ai(text):
    assert not is_clip_request(text)


def test_misheard_arc_before_clip_that():
    assert find_command("Or clip that.", check=lambda lean: True) == "clip that."
    assert find_command("Or clip that.", check=lambda lean: False) is None


def test_only_a_new_file_counts_as_a_clip(tmp_path):
    (tmp_path / "old.mp4").write_bytes(b"x")
    pressed = []
    saver = ClipSaver(lambda: pressed.append(1), lambda: [tmp_path], wait_seconds=0.3)
    with pytest.raises(ToolError, match="Instant Replay"):
        saver.save()
    assert pressed == [1]
    saver = ClipSaver(lambda: (tmp_path / "new.mp4").write_bytes(b"x"), lambda: [tmp_path])
    assert "new.mp4" in saver.save()


def test_the_ai_is_not_offered_the_clip_action(tools):
    names = [s["function"]["name"] for s in ToolBox(tools).schemas()]
    assert "save_clip" not in names and "open_app" in names


def test_every_line_is_recorded():
    for key in clip_lines.LINES:
        samples, rate = clip_lines.load(key)
        assert 1 < len(samples) / rate < 8 and np.abs(samples).max() > 0.05, key
    files = {path.stem for path in clip_lines.FOLDER.glob("*.wav")}
    assert files == set(clip_lines.LINES)
    last = ""
    for _ in range(50):
        line = clip_lines.pick(last)
        assert line != last and line in clip_lines.SAVED
        last = line


def test_the_small_listener_ignores_other_speech():
    """Uses the real model, on A.R.C.'s own recorded lines."""
    spotter = ClipSpotter()
    for key in ("good", "lighting", "failed"):
        samples, rate = clip_lines.load(key)
        times = np.arange(int(len(samples) * 16000 / rate)) * rate / 16000
        samples = np.interp(times, np.arange(len(samples)), samples).astype(np.float32)
        assert not any(spotter.feed(samples[i:i + 512]) for i in range(0, len(samples), 512))


def test_listener_reports_a_broken_microphone():
    class Broken:
        def __init__(self, on_block): ...
        def start(self): raise AudioError("No microphone.")
        def stop(self): ...

    failed = []
    listener = ClipListener(lambda name: None, failed.append, Broken, lambda: None)
    listener.start()
    listener._thread.join(5)
    assert failed == ["No microphone."]


# In the window

def close_for_a_game(app, window):
    window._save_settings(dataclasses.replace(window.settings, clip_when_closed=True))
    window.close()
    assert window.background.active and not window.isVisible()


def test_typed_clip_request_skips_the_ai(app, window, ollama, desktop):
    send(window, "clip that")
    wait_for(app, lambda: len(shown(window)) == 2)
    role, text = shown(window)[1]
    assert role == "assistant" and text.split("\n")[0] in clip_lines.SAVED.values()
    assert desktop.log == [("save replay",)] and ollama.requests == []
    assert [e.title.text() for e in window.history.entries.values()] == ["Save a game clip"]
    send(window, "hi")  # the chat still works afterwards
    wait_for(app, lambda: len(shown(window)) == 4)


def test_spoken_clip_request(app, window, ollama, fake_voice, desktop):
    fake_voice.heard = ["Arc, clip that."]
    window.conversation.mic_button.click()
    wait_for(app, lambda: fake_voice.played == 1)
    assert desktop.log == [("save replay",)] and ollama.requests == []


def test_failed_clip_says_so(app, window, desktop):
    desktop.replay_on = False
    send(window, "clip that")
    wait_for(app, lambda: len(shown(window)) == 2)
    assert shown(window)[1][0] == "error" and "Instant Replay" in shown(window)[1][1]


def test_closing_quits_unless_clips_are_on(app, window):
    window.close()
    assert not window.background.active and not window.isVisible()


def test_background_frees_memory_and_clips(app, window, ollama, fake_voice, desktop):
    ollama.loaded = {"qwen3.5:4b": 1}
    window._save_settings(dataclasses.replace(window.settings, always_listen=True))
    wait_for(app, lambda: window.voice.mic is MicState.ALWAYS)
    close_for_a_game(app, window)
    wait_for(app, lambda: ollama.unloaded == [("qwen3.5:4b", 0)])
    assert window.voice._speaker is None and window.voice.mic is MicState.OFF
    assert not window.system._timer.isActive() and not window._check_timer.isActive()
    fake_voice.clip_heard = True
    wait_for(app, lambda: fake_voice.played == 1)
    assert desktop.log == [("save replay",)] and ollama.requests == []
    assert window.voice._speaker is None, "the speech models must stay unloaded"

    window.come_to_front()
    assert window.isVisible() and not window.background.active
    assert shown(window)[-1][0] == "assistant"
    wait_for(app, lambda: window.voice.mic is MicState.ALWAYS)


def test_failed_clip_in_a_game_is_spoken(app, window, fake_voice, desktop, monkeypatch):
    notices = []
    monkeypatch.setattr(window.background, "notify", notices.append)
    desktop.replay_on = False
    close_for_a_game(app, window)
    fake_voice.clip_heard = True
    wait_for(app, lambda: fake_voice.played == 1)
    assert "Instant Replay" in notices[-1]


def test_quit_from_the_icon(app, window):
    close_for_a_game(app, window)
    window.background.quit_requested.emit()
    assert not window.background.active and not window._check_timer.isActive()


@pytest.mark.skipif(
    sys.platform != "win32" or "CI" not in os.environ, reason="presses real keys"
)
def test_the_shortcut_on_windows():
    import ctypes

    from computer.windows_api import WindowsDesktop

    state = ctypes.windll.user32.GetAsyncKeyState
    ctypes.windll.user32.keybd_event(0xA0, 0, 0, 0)  # hold Shift, as players do
    time.sleep(0.05)
    WindowsDesktop().press_save_replay()
    time.sleep(0.05)
    assert not any(state(key) & 0x8000 for key in (0xA0, 0x10, 0x12, 0x79))
