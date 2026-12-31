"""Shared fixtures, including a stand-in Ollama server on a real local port."""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent.parent))


from config.settings import DEFAULT_SARCASM  # noqa: E402


class FakeOllama:
    """Speaks the parts of the Ollama API that A.R.C. uses, over HTTP."""

    def __init__(self, port: int = 0) -> None:
        self.models = ["qwen3.5:4b"]
        self.reply = ["Hello", " there"]
        self.thoughts: list[str] = []
        self.delay = 0.0
        self.error: tuple[int, str] | None = None
        self.break_after: int | None = None  # drop the connection after N pieces
        self.done_reason = "stop"
        self.supports_thinking = True
        self.supports_tools = True
        # Tool calls to make, one list per request, before giving the normal reply.
        self.tool_rounds: list[list[tuple[str, dict]]] = []
        self.requests: list[dict] = []
        self.about = {"capabilities": ["completion", "vision", "tools", "thinking"]}
        self.unloaded: list[tuple] = []
        self.loaded: dict[str, int] = {}  # models in memory, and their size
        self.unloads = True  # whether asking to unload a model works
        self.client_left = threading.Event()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send_json(self, status, data):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/api/ps":
                    self.send_json(200, {"models": [
                        {"name": n, "size": s} for n, s in fake.loaded.items()
                    ]})
                    return
                self.send_json(200, {"models": [{"name": n} for n in fake.models]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/generate":
                    fake.unloaded.append((body["model"], body["keep_alive"]))
                    if body["keep_alive"] == 0 and "prompt" not in body and fake.unloads:
                        fake.loaded.pop(body["model"], None)
                    self.send_json(200, {"done": True, "done_reason": "unload"})
                    return
                if self.path == "/api/show":
                    known = body["model"] in fake.models
                    self.send_json(*(200, fake.about) if known else (404, {"error": "not found"}))
                    return
                fake.requests.append(body)
                if body["think"] and not fake.supports_thinking:
                    self.send_json(400, {"error": '"m" does not support thinking'})
                    return
                if body.get("tools") and not fake.supports_tools:
                    self.send_json(400, {"error": '"m" does not support tools'})
                    return
                if fake.error:
                    self.send_json(fake.error[0], {"error": fake.error[1]})
                    return
                self.send_response(200)
                self.end_headers()
                calls = fake.tool_rounds.pop(0) if fake.tool_rounds else []
                try:
                    if calls:
                        self.line({"message": {"content": "", "tool_calls": [
                            {"function": {"name": n, "arguments": a}} for n, a in calls
                        ]}, "done": False})
                        self.line({"message": {"content": ""}, "done": True})
                        return
                    for text in fake.thoughts:
                        self.line({"message": {"content": "", "thinking": text}, "done": False})
                    for index, text in enumerate(fake.reply):
                        if index == fake.break_after:
                            return
                        self.line({"message": {"content": text}, "done": False})
                        time.sleep(fake.delay)
                    self.line({
                        "message": {"content": ""}, "done": True,
                        "done_reason": fake.done_reason,
                        "eval_count": 50, "eval_duration": 1_000_000_000,
                    })
                except OSError:
                    fake.client_left.set()

            def line(self, data):
                self.wfile.write(json.dumps(data).encode() + b"\n")
                self.wfile.flush()

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.host = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def chat_in(messages: list[dict]) -> list[str]:
    """What was said in the real conversation, without the instructions and examples."""
    from config.settings import SARCASM_LEVELS
    from core.assistant import examples

    kinds = [(act, level) for act in (True, False) for level in range(len(SARCASM_LEVELS))]
    for can_act, sarcasm in kinds:
        shown = examples(can_act, sarcasm)
        if messages[1:1 + len(shown)] == shown:
            return [m["content"] for m in messages[1 + len(shown):]]
    raise AssertionError("The examples are missing")


class FakeDesktop:
    """Records window and media actions instead of doing them."""

    def __init__(self) -> None:
        self.titles = ["Untitled - Notepad", "Spotify Premium"]
        self.log: list[tuple] = []
        self.replay_on = True  # NVIDIA Instant Replay
        self.videos: Path | None = None
        self.programs = {"Untitled - Notepad": "notepad.exe", "Spotify Premium": "spotify.exe"}
        self.front = ("", "")  # the program file and the title
        self.window = None  # the one in use, or None for A.R.C. itself
        self.minimized: set[str] = set()
        self.typed: list[tuple[str, str]] = []  # the window's title, and what was typed there
        self.admin: set[str] = set()  # titles that can't be typed into
        self.stubborn: set[str] = set()  # titles that stay open when asked to close
        self.background: set[str] = set()  # programs that keep running without a window

    def windows(self):
        from computer.windows_api import Window

        return [Window(hash(t), t) for t in self.titles]

    def focus(self, window):
        self.log.append(("focus", window.title))
        self.use(window.title)

    def use(self, title):
        """Put this window in front, or A.R.C. itself with ""."""
        from computer.windows_api import Window

        self.window = Window(hash(title), title) if title else None

    def front_window(self):
        return self.window

    def on_screen(self, window):
        return window.title in self.titles and window.title not in self.minimized

    def type_text(self, window, text, check):
        from core.tools import ToolError

        if window.title in self.admin:
            raise ToolError("It runs as administrator.")
        check()
        self.typed.append((window.title, text))

    def show(self, window, how):
        self.log.append((how, window.title))

    def snap(self, window, side):
        self.log.append(("snap", side, window.title))

    def close(self, window):
        self.log.append(("close", window.title))
        if window.title not in self.stubborn:
            self.titles.remove(window.title)

    def program(self, window):
        return self.programs.get(window.title, "")

    def in_front(self):
        return self.front

    def process_in_front(self):
        return 0

    def running(self, programs):
        return self.background & set(programs)

    def press_media_key(self, action, times=1):
        self.log.append(("key", action, times))

    def press_save_replay(self):
        self.log.append(("save replay",))
        if self.replay_on:
            (self.videos / "Some Game").mkdir(exist_ok=True)
            (self.videos / "Some Game" / f"clip_{len(self.log)}.mp4").write_bytes(b"x")


@pytest.fixture(autouse=True)
def usual_tone():
    from core import tone

    yield
    tone.set_level(DEFAULT_SARCASM)


@pytest.fixture
def desktop():
    return FakeDesktop()


@pytest.fixture
def started():
    """Names of the apps and files that were opened."""
    return []


@pytest.fixture
def game(desktop, started):
    from computer.apps import App, AppLauncher
    from computer.games import Game, GameLibrary
    from core.game_mode import GameMode

    apps = [App("Notepad", "n"), App("Minecraft Launcher", "m"), App("Terminal", "t")]
    games = [Game("Rocket League", "steam://rungameid/252950"), Game("Hades II", "steam://rungameid/1")]
    launcher = AppLauncher(lambda: apps, lambda app: started.append(app.name))
    return GameMode(GameLibrary(launcher, lambda: games, started.append), desktop)


class FakeMusic:
    """Windows' list of apps that can play something."""

    def __init__(self) -> None:
        self.apps: dict[str, bool] = {}  # id, and whether it plays
        self.obeys = True  # whether an app starts when asked to
        self.asked: list[str] = []

    def sessions(self, play=""):
        from computer.music import Session

        if play:
            self.asked.append(play)
            self.apps[play] = self.obeys
        return [Session(app, playing) for app, playing in self.apps.items()]


@pytest.fixture
def media():
    return FakeMusic()


@pytest.fixture
def routines(game, desktop, media):
    from computer.music import MusicPlayer
    from core.routines import Routines

    return Routines(game.library, game.closer, MusicPlayer(game.library, desktop, media.sessions))


@pytest.fixture
def reading():
    """What the performance check finds. Tests change it."""
    from computer.performance import GB, Nvidia, Program, Reading

    return Reading(
        cpu=40, busiest_core=60, ram_used=9 * GB, ram_total=15.7 * GB, gpu=70,
        nvidia=Nvidia(70, 4 * GB, 8 * GB, 70, False),
        game=Program("hades2.exe", label="Hades II", gpu=65, ram=3 * GB), game_in_front=True,
        others=[
            Program("chrome.exe", ram=2.5 * GB), Program("a.r.c.", "self", ram=GB),
            Program("ollama.exe", "ai"),
            Program("msmpeng.exe", "windows", "Windows Defender"),
        ],
    )


@pytest.fixture
def library(desktop, tmp_path):
    from computer.clip_library import ClipLibrary

    return ClipLibrary(tmp_path / "clips.json", lambda: [desktop.videos])


@pytest.fixture
def tools(desktop, started, tmp_path, reading, library):
    from types import SimpleNamespace

    from computer.apps import App, AppLauncher
    from computer.clips import ClipSaver
    from computer.files import FileFinder
    from computer.toolset import build_tools

    folder = tmp_path / "Documents"
    folder.mkdir()
    for name in ("Resume 2026.pdf", "resume-old.docx", "resume tool.exe", "notes.txt"):
        (folder / name).write_text("x")
    desktop.videos = tmp_path / "Videos"
    desktop.videos.mkdir()
    apps = [
        App("Google Chrome", "Chrome"), App("Notepad", "Notepad"), App("Spotify", "Spotify"),
        App("Windows PowerShell", "ps"), App("Visual Studio Code", "code"),
        App("Visual Studio 2022", "vs"), App("Uninstall Spotify", "un"),
    ]
    return build_tools(
        AppLauncher(lambda: apps, lambda app: started.append(app.name)),
        FileFinder([folder], lambda p: started.append(p.name), lambda p: started.append(p)),
        desktop,
        ClipSaver(desktop.press_save_replay, lambda: [desktop.videos], wait_seconds=0.6,
                  keep=library.add),
        SimpleNamespace(read=lambda: reading),
    )


class FakeVoice:
    """Stands in for the microphone, the speech engines and the speakers."""

    def __init__(self) -> None:
        self.heard: list[str] = []  # phrases that will be "spoken" to the microphone
        self.said: list[str] = []
        self.played = 0
        self.clip_heard = False  # "Arc, clip that", for the small listener
        self.hold = False  # keep "playing" until interrupted
        self.missing = []
        fake = self

        class Microphone:
            active = True

            def __init__(self, on_block):
                self._on_block, self._done = on_block, threading.Event()

            def start(self):
                threading.Thread(target=self._run, daemon=True).start()

            def _run(self):
                import numpy as np

                while not self._done.wait(0.01):
                    self._on_block(np.zeros(512, dtype=np.float32))

            def stop(self):
                self._done.set()

        class Player:
            def __init__(self, on_levels):
                self.idle = threading.Event()
                self.idle.set()

            def play(self, samples, rate):
                fake.played += 1
                self.idle.clear()
                if not fake.hold:
                    self.idle.set()

            def stop(self):
                self.idle.set()

            close = stop

        self.microphone, self.player = Microphone, Player

    # Detector
    speaking = False

    def reset(self):
        pass

    def feed(self, block):
        return [block] if self.heard else []

    # Recognizer
    def transcribe(self, samples, lean=3.0):
        return self.heard.pop(0)

    # Synthesizer
    def speak(self, text, cancelled):
        import numpy as np

        self.said.append(text)
        return np.ones(8), 16000


@pytest.fixture
def fake_voice():
    return FakeVoice()


@pytest.fixture
def voice(fake_voice, tmp_path):
    from interface.voice_controller import VoiceController
    from voice.engines import Engines
    from voice.model_store import ModelStore
    from voice.taught import TaughtStore

    store = ModelStore(tmp_path / "models", fake_voice.missing)
    return VoiceController(
        store, lambda _: Engines(fake_voice, fake_voice, fake_voice),
        fake_voice.microphone, fake_voice.player, TaughtStore(tmp_path / "my-arc.npz"),
    )


@pytest.fixture
def ollama():
    fake = FakeOllama()
    yield fake
    fake.close()


@pytest.fixture(scope="session")
def app():
    from main import create_app

    return create_app(["arc"])


class FakeSky:
    """Stands in for open-meteo.com, with the answers that its documentation shows."""

    def __init__(self):
        self.places = {"portland, maine": {
            "id": 1, "name": "Portland", "latitude": 43.65737, "longitude": -70.2589,
            "country_code": "US", "country": "United States", "admin1": "Maine",
        }}
        self.forecast = {
            "current": {"time": "2026-12-31T07:00", "interval": 900,
                        "temperature_2m": -3.6, "weather_code": 71},
            "daily": {"time": ["2026-12-31"], "weather_code": [73],
                      "temperature_2m_max": [30.2], "temperature_2m_min": [-8.1],
                      "precipitation_probability_max": [80]},
        }
        self.error = None  # raised instead of answering
        self.status = 200
        self.requests = []
        self.transport = httpx.MockTransport(self._answer)

    def _answer(self, request):
        self.requests.append(request.url)
        if self.error:
            raise self.error
        if self.status != 200:
            return httpx.Response(self.status, json={"error": True, "reason": "No"})
        if request.url.host == "geocoding-api.open-meteo.com":
            found = self.places.get(request.url.params["name"].lower())
            # Without a match, there is no "results" at all.
            return httpx.Response(200, json={"results": [found]} if found else {"id": 0})
        assert request.url.host == "api.open-meteo.com"
        return httpx.Response(200, json=self.forecast)


@pytest.fixture
def sky():
    return FakeSky()


@pytest.fixture
def background(app, fake_voice, monkeypatch):
    from functools import partial

    from interface.background import Background
    from interface.icon import app_icon
    from voice.clip_listener import ClipListener

    class Spotter:
        def feed(self, block):
            heard, fake_voice.clip_heard = fake_voice.clip_heard, False
            return "clip" if heard else ""

    monkeypatch.setattr(Background, "available", staticmethod(lambda: True))
    return Background(
        app_icon(), partial(ClipListener, microphone=fake_voice.microphone, spotter=Spotter)
    )


class FakeScreen:
    """A screen with one window on it. Each pixel tells where it is."""

    def __init__(self):
        from computer.screen import View

        self.now = View((0, 0, 1920, 1200), "Error", "game.exe", (100, 200, 500, 400))
        self.colour = 0xFFFFFF
        self.grabbed = []

    def view(self):
        return self.now

    def grab(self, box):
        from PySide6.QtGui import QImage

        self.grabbed.append(box)
        image = QImage(box[2] - box[0], box[3] - box[1], QImage.Format.Format_RGB32)
        image.fill(self.colour)
        return image


@pytest.fixture
def screen():
    return FakeScreen()


@pytest.fixture
def window(app, ollama, tools, voice, background, game, routines, sky, screen, library,
           tmp_path, capfd):
    from computer.screen import Camera
    from computer.weather import Weather
    from config.settings import Settings, SettingsStore
    from interface.main_window import MainWindow
    from interface.status_ring import AIState
    from ui_helpers import wait_for

    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings(host=ollama.host))
    window = MainWindow(
        store, tools, voice, background, game, routines, weather=Weather(sky.transport),
        camera=Camera(screen).take, library=library,
    )
    window.show()
    wait_for(app, lambda: window.ring.state is AIState.READY)
    yield window
    window._quitting = True
    window.close()
    # Qt only prints errors raised while drawing, so look for them here.
    assert "Error calling Python override" not in capfd.readouterr().err
