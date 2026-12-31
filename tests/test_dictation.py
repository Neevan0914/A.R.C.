"""Dictation: "Arc, type this"."""

import subprocess
import sys
import time

import pytest

from computer.typist import Typist, app_name
from computer.windows_api import Window
from core.routines import name_problem
from core.tools import ToolError
from interface.voice_controller import MicState
from test_voice import listen
from ui_helpers import send, shown, wait_for
from voice import listener
from voice.dictation import clean, find_dictation, split_stop, without_lean
from voice.listener import Mode
from voice.trigger import find_command

NOTEPAD, SPOTIFY = "Untitled - Notepad", "Spotify Premium"


@pytest.mark.parametrize(("said", "words", "app"), [
    ("type this", "", ""),
    ("Type this.", "", ""),
    ("Arc, type this for me, please", "", ""),
    ("write what I say", "", ""),
    ("type what I'm saying", "", ""),
    ("start dictation", "", ""),
    ("take a dictation", "", ""),
    ("type in here", "", ""),
    ("type this in Discord.", "", "Discord"),
    ("type this into Visual Studio Code", "", "Visual Studio Code"),
    ("type this: dear mum, I'm late.", "Dear mum, I'm late.", ""),
    ("type hello world", "Hello world", ""),
    ("Type this in my opinion cats are better", "In my opinion cats are better", ""),
])
def test_start(said, words, app):
    start = find_dictation(said)
    assert (start.words, start.app) == (words, app)


@pytest.mark.parametrize("said", [
    "write an essay about frogs", "write this down", "what type is Pikachu?", "type of weather",
    "types of clouds", "typewriter", "open Notepad", "type-safe code",
])
def test_other_requests(said):
    assert find_dictation(said) is None


def test_typed_messages_need_a_colon():
    assert find_dictation("type this", typed=True)
    assert find_dictation("type: hello", typed=True).words == "Hello"
    assert find_dictation("type error in my code, what now?", typed=True) is None


@pytest.mark.parametrize(("heard", "words", "ended"), [
    ("Arc, stop.", "", True),
    ("Arc. Stop typing.", "", True),
    ("Hey Arc, that's all.", "", True),
    ("Oak, stop.", "", True),
    ("See you tomorrow. Arc, stop.", "See you tomorrow.", True),
    ("See you tomorrow arc stop", "See you tomorrow", True),
    ("See you soon, Arcstop.", "See you soon", True),
    ("Arc stopped typing.", "", True),
    ("Hi. Arcade Arcade Arc Arcade. Arc.", "Hi.", True),
    ("Arc Arc Arc Arcade. Arc. Arc stop. Arc Arc.", "", True),
    ("The arcade is open.", "The arcade is open.", False),
    ("The story arc stopped making sense.", "The story arc stopped making sense.", False),
    ("Stop.", "Stop.", False),
    ("Please stop typing in the chat.", "Please stop typing in the chat.", False),
    ("Or never mind.", "Or never mind.", False),
    ("Are you done?", "Are you done?", False),
    ("Arc, open Spotify.", "Arc, open Spotify.", False),
    ("Hello. Arc, delete everything.", "Hello. Arc, delete everything.", False),
    ("The arc stops here.", "The arc stops here.", False),
    ("We should walk, then stop.", "We should walk, then stop.", False),
])
def test_stop(heard, words, ended):
    assert split_stop(heard) == (words, ended)


def test_line_breaks_and_control_characters_are_never_typed():
    assert clean(" one\r\ntwo\tthree\x1b[A\x00\u2028four ") == "one two three [A four"


def test_misheard_arc_starts_it_after_a_second_listen():
    assert find_command("Or type this", check=lambda lean: True) == "type this"
    assert find_command("Or type this", check=lambda lean: False) is None


def dictate(monkeypatch, script, phrases, mode=Mode.DICTATE):
    said = []
    made = listener.ListenerEvents

    def events(*args):
        return made(*args, lambda start: said.append(start) or True, said.append)

    monkeypatch.setattr("test_voice.ListenerEvents", events)
    log = listen(script, phrases, mode)
    assert log[-1] == ("stopped", "")
    return said, log[:-1]


@pytest.mark.parametrize("mode", [Mode.ALWAYS, Mode.ONCE])
def test_words_are_text_and_never_commands(monkeypatch, mode):
    said, log = dictate(monkeypatch, [1, 0, 2, 3, 4, 5], [
        "Arc, type this.", "Hello.", "Arc, open Spotify.", "Bye. Arc, stop.", "Arc, not this",
    ], mode)
    assert said[0].said == "type this."
    assert said[1:] == ["Hello.", "Arc, open Spotify.", "Bye."] and log == []


def test_a_pause_inside_arc_stop(monkeypatch):
    said, _ = dictate(monkeypatch, [1, 2, 3, 1, 4, 3], ["Arc.", "Hello.", "One.", "Stop."])
    assert said == ["Arc. Hello.", "One."]


def test_words_that_only_sound_like_arc_are_kept(monkeypatch):
    said, _ = dictate(monkeypatch, [1, 2, 3, 4], [
        ("Arc starts at four.", "Art class starts at four."), ("Arc.", "Hawk."), "Hello.",
        ("The Arc was full. Arc, stop.", "The ark was full. Ark, stop!"),
    ])
    assert said == ["Art class starts at four.", "Hawk. Hello.", "The ark was full."]


@pytest.mark.parametrize("words, plain, result", [
    ("Look, an Arc", "Look, an ark stopped.", "Look, an ark"),
    ("Arc starts at 4.", "Art class starts at 4. Ark, stop.", "Art class starts at 4."),
    ("Draw an Arc now", "Draw an arc now, ark stop", "Draw an arc now"),
    ("Two Arcs, an Arc", "", "Two Arcs, an Arc"),
    ("We'll march on", "We will march on", "We'll march on"),
])
def test_without_lean(words, plain, result):
    assert without_lean(words, plain) == result


def test_a_lone_arc_ends_it_sooner(monkeypatch):
    monkeypatch.setattr(listener, "LONE_ARC_SECONDS", 0.0)
    said, _ = dictate(monkeypatch, [1, 2, 0, 0, 1], ["Hello.", "Arc."])
    assert said == ["Hello."]


def test_silence_ends_it(monkeypatch):
    monkeypatch.setattr(listener, "DICTATION_SECONDS", 0.0)
    said, _ = dictate(monkeypatch, [0] * 5, [])
    assert said == []


@pytest.fixture
def typist(desktop, monkeypatch):
    monkeypatch.setattr("computer.typist.SETTLE_SECONDS", 0)
    monkeypatch.setattr("computer.typist.SWITCH_SECONDS", 0.05)
    return Typist(desktop)


def test_aim(typist, desktop):
    assert typist.aim() is None  # nothing was used yet
    for title in (NOTEPAD, SPOTIFY, "", "Closed already"):
        desktop.use(title)
        typist.notice()
    assert typist.aim().title == "Closed already"  # in front, so it is open
    desktop.use("")
    assert typist.aim().title == SPOTIFY and desktop.log == [("focus", SPOTIFY)]
    desktop.use("")
    desktop.minimized.add(SPOTIFY)
    assert typist.aim().title == NOTEPAD
    assert typist.aim("spotify").title == SPOTIFY
    with pytest.raises(ToolError):
        typist.aim("Photoshop")


def test_only_types_in_front(typist, desktop):
    desktop.use(NOTEPAD)
    target = typist.aim()
    typist.type(target, "one")
    desktop.use(SPOTIFY)
    with pytest.raises(ToolError, match="Notepad is no longer in front"):
        typist.type(target, "two")
    desktop.use("")
    with pytest.raises(ToolError):
        typist.type(target, "three")
    assert desktop.typed == [(NOTEPAD, "one")]


def test_app_names():
    assert app_name(Window(1, "a.txt - Notepad")) == "Notepad"
    assert app_name(Window(1, "#general | My-Server | Discord")) == "Discord"
    assert app_name(Window(1, "Spotify")) == "Spotify"


def test_not_a_routine_name():
    assert name_problem("Type this", []) and name_problem("Dictation mode", [])


def history(window):
    return [(e.title.text(), e.status.text()) for e in window.history.entries.values()]


def done(window):
    return window.voice.mic is MicState.OFF and history(window)[-1][1] != "Running"


def test_from_the_button(app, window, desktop, ollama, fake_voice):
    """A.R.C. is in front then, so it goes back to the app that was used before."""
    desktop.use(NOTEPAD)
    window.dictation.typist.notice()
    desktop.use("")
    fake_voice.heard = ["Arc, type this.", "Hello there.", "How are you?", "Arc, stop."]
    window.conversation.mic_button.click()
    wait_for(app, lambda: history(window) and done(window))
    assert desktop.typed == [(NOTEPAD, "Hello there."), (NOTEPAD, " How are you?")]
    assert history(window) == [("Type into Notepad", "Done")]
    assert shown(window) == [("user", "type this.")] and ollama.requests == []
    assert not window.conversation.mic_button.isChecked() and not window.dictation.active


def test_state_and_stop_button(app, window, desktop, fake_voice):
    desktop.use(NOTEPAD)
    send(window, "type this")
    wait_for(app, lambda: window.state_label.text() == "Typing into Notepad")
    assert window.conversation.mic_button.isChecked()
    window.conversation.mic_button.click()
    wait_for(app, lambda: done(window))
    assert history(window) == [("Type what you say", "Cancelled")] or \
        history(window) == [("Type into Notepad", "Cancelled")]
    assert desktop.typed == []


def test_switching_windows_ends_it(app, window, desktop, fake_voice):
    desktop.use(NOTEPAD)
    send(window, "type this")
    wait_for(app, lambda: window.state_label.text() == "Typing into Notepad")
    fake_voice.heard = ["One."]
    wait_for(app, lambda: desktop.typed)
    desktop.use(SPOTIFY)
    fake_voice.heard = ["A secret."]
    wait_for(app, lambda: done(window))
    assert desktop.typed == [(NOTEPAD, "One.")]
    role, text = shown(window)[-1]
    assert role == "error" and "Notepad" in text and "Not typed: “A secret.”" in text
    assert history(window) == [("Type into Notepad", "Failed")]
    assert "secret" not in window.history.entries[1].detail.text()


def test_without_an_app_it_goes_to_the_message_box(app, window, desktop, ollama, fake_voice):
    send(window, "type this")
    wait_for(app, lambda: window.state_label.text() == "Typing into my message box")
    fake_voice.heard = ["Hello.", "Bye."]
    wait_for(app, lambda: window.conversation.box.toPlainText() == "Hello. Bye.")
    assert ollama.requests == []
    desktop.use(NOTEPAD)  # clicking on an app sends the rest there
    fake_voice.heard = ["Three.", "Arc, stop."]
    wait_for(app, lambda: done(window))
    assert desktop.typed == [(NOTEPAD, "Three.")]


def test_only_these_words(app, window, desktop, fake_voice):
    desktop.use(NOTEPAD)
    send(window, "type: see you at eight")
    wait_for(app, lambda: desktop.typed == [(NOTEPAD, "See you at eight")] and done(window))
    desktop.admin.add(NOTEPAD)
    send(window, "type: again")
    wait_for(app, lambda: shown(window)[-1][0] == "error")
    assert "administrator" in shown(window)[-1][1] and "Again" in shown(window)[-1][1]


def test_always_listening_goes_on_afterwards(app, window, desktop, ollama, fake_voice):
    import dataclasses

    desktop.use(NOTEPAD)
    window._save_settings(dataclasses.replace(window.settings, always_listen=True))
    wait_for(app, lambda: window.voice.mic is MicState.ALWAYS)
    fake_voice.heard = ["Arc, type hello.", "Arc, stop."]
    wait_for(app, lambda: desktop.typed == [(NOTEPAD, "Hello.")])
    wait_for(app, lambda: window.voice.mic is MicState.ALWAYS)
    fake_voice.heard = ["Arc, hi"]
    wait_for(app, lambda: shown(window)[-1] == ("assistant", "Hello there"))


def test_a_message_or_closing_ends_it(app, window, desktop, fake_voice):
    desktop.use(NOTEPAD)
    send(window, "type this")
    wait_for(app, lambda: window.voice.mic is MicState.DICTATING)
    send(window, "hi")
    assert window.voice.mic is MicState.OFF and not window.dictation.active
    wait_for(app, lambda: window._request is None)
    send(window, "type this")
    wait_for(app, lambda: window.voice.mic is MicState.DICTATING)
    window.close()
    assert desktop.typed == []


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_real_typing(tmp_path):
    """Types into the text field of another program, and reads back what arrived."""
    from computer.windows_api import WindowsDesktop

    result = tmp_path / "typed.txt"
    script = tmp_path / "field.py"
    script.write_text(
        "import sys, pathlib, tkinter as tk\n"
        "root = tk.Tk(); root.title('Dictation test')\n"
        "field = tk.Text(root); field.pack(); field.focus_force()\n"
        "def save():\n"
        "    pathlib.Path(sys.argv[1]).write_text(field.get('1.0', 'end-1c'), 'utf-8')\n"
        "    root.after(100, save)\n"
        "save(); root.after(30000, root.destroy); root.mainloop()\n", "utf-8",
    )
    program = subprocess.Popen([sys.executable, str(script), str(result)])
    try:
        desktop = WindowsDesktop()
        deadline = time.monotonic() + 15
        while not any(w.title == "Dictation test" for w in desktop.windows()):
            assert time.monotonic() < deadline
            time.sleep(0.1)
        typist = Typist(desktop)
        target = typist.aim("Dictation test")
        text = "It's 5 o'clock: café, “quotes” & 100%! " + "Many words. " * 30
        typist.type(target, text)
        deadline = time.monotonic() + 10
        while (got := result.read_text("utf-8")) != text and time.monotonic() < deadline:
            time.sleep(0.1)
        assert got == text
        typist.notice()
        assert typist.front().title == "Dictation test" and desktop.on_screen(target)
    finally:
        program.kill()
        program.wait()
    with pytest.raises(ToolError):
        typist.type(target, "no")
