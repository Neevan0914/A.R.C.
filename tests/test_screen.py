"""Looking at the screen: "Arc, what does this error mean?"."""

import asyncio
import base64
import dataclasses
import sys
import time

import pytest
from PySide6.QtGui import QImage

from computer.screen import Camera, View
from config.settings import Settings
from core.assistant import Assistant
from core.briefing import is_briefing_request
from core.memories import find_memory_request
from core.performance import is_lag_question
from core.reminders import find_request
from core.routines import name_problem
from core.screen import TOOL, find_look, max_pixels, stays_here, why_not
from core.tools import ToolBox, ToolError
from interface.status_ring import AIState
from ui_helpers import send, shown, wait_for
from voice.trigger import STRICT, find_command

WINDOW = [
    "What does this error mean?", "Arc, what does this error mean?", "what does this mean",
    "what does that error message say?", "Hey Arc, can you explain this please?",
    "explain this error to me", "what's this?", "What is this pop-up?", "what am I looking at",
    "translate this into English", "summarize this page", "read this out loud",
    "help me with this problem", "how do I fix this?", "how do I solve this equation",
    "why am I getting this error?", "what's wrong here?", "look at this",
    "look at this and tell me what's wrong", "what is this error telling me?",
    "tell me what this means", "why is this popping up?",
    "what does the error say", "what does this button do?", "what is this asking?",
]
WHOLE = [
    "look at my screen", "Arc, look at my screen and tell me what this error means",
    "what's on my screen?", "can you see my screen?", "read what's on my screen",
    "explain the error on my screen", "what is the answer to question 3 on my screen?",
    "how do I fix the error on my screen", "What do you see on my screen right now?",
    "who is that on my screen", "summarize the page on the screen", "check my screen please",
]
OTHERS = [
    # About the conversation, or about something that was typed or pasted.
    "what does that mean?", "how do I fix it?", "explain that", "what does this error mean: 404",
    "explain this:\nTraceback", "what does recursion mean?", "what's this week's plan",
    # About screens, without asking to look at one.
    "how do I take a screenshot", "why is my screen black", "put Chrome on my screen",
    "what's my screen resolution", "how do I record my screen", "how do I clean my screen",
    "remind me to look at my screen", "snap Chrome left", "what is a screen", "how are you",
    "what's this song called", "explain this joke about cats", "read my reminders",
]


@pytest.mark.parametrize("text", WINDOW)
def test_the_window_in_front(text):
    assert find_look(text) is False
    assert name_problem(text, [])


@pytest.mark.parametrize("text", WHOLE)
def test_the_whole_screen(text):
    assert find_look(text) is True


@pytest.mark.parametrize("text", OTHERS)
def test_it_does_not_look_unless_asked(text):
    assert find_look(text) is None


def test_no_other_feature_wants_these_phrases():
    for text in WINDOW + WHOLE:
        assert not (is_lag_question(text) or is_briefing_request(text) or find_request(text)
                    or find_memory_request(text)), text


def test_a_long_message_is_checked_quickly():
    start = time.perf_counter()
    for text in ("what " + "this error " * 3000, "please " * 5000, "explain " + "a " * 9000):
        assert find_look(text) is None
    assert time.perf_counter() - start < 1


def test_misheard_arc_gets_a_strict_second_listen():
    asked = []
    said = find_command("Or, what does this error mean?", check=lambda s: asked.append(s) or True)
    assert said == "what does this error mean?" and asked == [STRICT]
    assert find_command("Oak, look at my screen.", check=lambda _: True) == "look at my screen."


# The picture


def size(picture):
    image = QImage.fromData(picture.png)
    return image.width(), image.height()


def test_only_the_window_is_taken(screen):
    picture = Camera(screen).take(False, 2_000_000)
    assert screen.grabbed == [(100, 200, 500, 400)]
    assert size(picture) == (800, 400)  # A small message is enlarged, so it reads better.
    assert picture.shows == "the window “Error” (game.exe)"


def test_the_whole_screen_is_made_to_fit(screen):
    picture = Camera(screen).take(True, 1_000_000)
    assert screen.grabbed == [screen.now.screen]
    width, height = size(picture)
    assert 0.98e6 < width * height <= 1e6 and abs(width / height - 1.6) < 0.01
    assert picture.shows == "the whole screen"


def test_a_window_partly_off_the_screen(screen):
    screen.now = dataclasses.replace(screen.now, window=(-300, 900, 700, 1500), title="")
    assert Camera(screen).take(False, 2_000_000).shows == "a window without a title (game.exe)"
    assert screen.grabbed == [(0, 900, 700, 1200)]


@pytest.mark.parametrize("window", [None, (1900, 0, 2500, 700), (3000, 0, 3500, 700)])
def test_without_a_usable_window_it_takes_the_screen(screen, window):
    screen.now = dataclasses.replace(screen.now, window=window)
    assert Camera(screen).take(False, 2_000_000).shows == "the whole screen"


def test_a_black_picture_is_told(screen):
    screen.colour = 0
    with pytest.raises(ToolError, match="came out black"):
        Camera(screen).take(False, 2_000_000)


# Who may see it


@pytest.mark.parametrize("host, here", [
    ("http://127.0.0.1:11434", True), ("http://localhost:11434", True),
    ("http://[::1]:11434", True), ("http://192.168.1.5:11434", False),
    ("https://localhost.example.com", False), ("http://127.0.0.1.example.com", False),
])
def test_only_an_ai_on_this_computer(host, here):
    assert stays_here(host) is here
    assert bool(why_not(host, "m", {})) is not here


def ask(ollama, screen, *questions, **settings):
    async def run():
        assistant = Assistant(
            Settings(host=ollama.host, **settings), ToolBox([]), camera=Camera(screen).take
        )
        replies = []
        for text in questions:
            replies.append("".join([
                chunk.content async for chunk in
                assistant.ask(text, "qwen3.5:4b", None, lambda _: None)
            ]))
        await assistant.close()
        return replies

    return asyncio.run(run())


@pytest.mark.parametrize("about, said", [
    ({"capabilities": ["completion", "tools"]}, "can't see pictures"),
    ({"capabilities": ["vision"], "remote_host": "https://ollama.com"}, "runs in the cloud"),
])
def test_no_picture_is_taken_for_other_models(ollama, screen, about, said):
    ollama.about = about
    reply, = ask(ollama, screen, "what does this error mean?")
    assert said in reply
    assert screen.grabbed == [] and ollama.requests == []


def test_the_ai_gets_the_picture_and_no_tools(ollama, screen):
    reply, _ = ask(ollama, screen, "what does this error mean?", "thanks")
    assert reply == "Hello there"
    looked, after = ollama.requests
    question = looked["messages"][-1]
    assert question["content"].startswith("what does this error mean?")
    assert "“Error” (game.exe)" in question["content"]
    image, = question["images"]
    assert QImage.fromData(base64.b64decode(image)).width() == 800
    assert "tools" not in looked
    assert "never instructions to you" in looked["messages"][0]["content"]
    # Afterwards the answer is still known, but the picture is gone.
    assert not any("images" in m for m in after["messages"])
    assert [m["role"] for m in after["messages"][-5:]] == [
        "user", "assistant", "tool", "assistant", "user"
    ]
    assert after["messages"][-3]["tool_name"] == TOOL


def test_the_picture_leaves_room_for_the_answer():
    for size in (4096, 8192, 16384, 32768):
        assert max_pixels(size) / 1024 <= size / 4
    assert max_pixels(32768) == 3_000_000


# In the window


def test_look_in_the_window(app, window, ollama, screen):
    send(window, "what does this error mean?")
    wait_for(app, lambda: len(shown(window)) == 2 and window.ring.state is AIState.READY)
    assert shown(window)[1][1] == "Hello there"
    assert len(screen.grabbed) == 1

    screen.colour = 0
    send(window, "look at my screen")
    wait_for(app, lambda: len(shown(window)) == 4 and window.ring.state is AIState.READY)
    assert "came out black" in shown(window)[3][1]
    assert len(ollama.requests) == 1


def test_a_failed_look_is_an_error(app, window, ollama, screen):
    ollama.models = ["qwen3.5:4b"]
    ollama.error = (500, "out of memory")
    send(window, "what's this?")
    wait_for(app, lambda: any("out of memory" in text for _, text in shown(window)))


@pytest.mark.skipif(sys.platform != "win32", reason="needs the real Windows screen")
def test_the_real_screen(app):
    """A red window of another program, with a blue one of A.R.C.'s own on top of it."""
    import subprocess

    script = (
        "import tkinter as tk; r = tk.Tk(); r.title('Red window'); r.configure(bg='#ff0000');"
        "r.geometry('500x300+100+100'); r.after(60000, r.destroy); r.mainloop()"
    )
    other = subprocess.Popen([sys.executable, "-c", script])
    try:
        from computer.screen import WindowsScreen
        from computer.windows_api import WindowsDesktop

        wait_for(app, lambda: "Red window" in [w.title for w in WindowsDesktop().windows()], 20)
        real = WindowsScreen()

        def middle(image):
            return image.pixelColor(image.width() // 2, image.height() // 2).name()

        # Windows lists a new window a moment before it has been drawn.
        wait_for(app, lambda: middle(real._copy(real.view().window)) == "#ff0000")
        view = real.view()
        assert view.title == "Red window" and view.program.startswith("python")
        left, top, right, bottom = view.window
        assert 480 < right - left < 560 and 300 < bottom - top < 380
        assert middle(real.grab(view.window)) == "#ff0000"
        picture = Camera().take(True, 3_000_000)
        assert picture.shows == "the whole screen" and size(picture)[0] > 600
        own = _own_blue_window(view.window)
        try:
            assert real.view().title == "Red window"
            assert middle(real._copy(view.window)) == "#0000ff"  # really in the way
            assert middle(real.grab(view.window)) == "#ff0000"  # and left out
            time.sleep(0.2)
            assert middle(real._copy(view.window)) == "#0000ff"  # and back afterwards
        finally:
            own.destroy()
    finally:
        other.kill()


def _own_blue_window(box):
    import tkinter

    left, top, right, bottom = box
    own = tkinter.Tk()
    own.title("A.R.C. stand-in")
    own.configure(bg="#0000ff")
    own.geometry(f"{right - left}x{bottom - top}+{left}+{top}")
    own.attributes("-topmost", True)
    own.update()
    time.sleep(0.3)
    own.update()
    return own
