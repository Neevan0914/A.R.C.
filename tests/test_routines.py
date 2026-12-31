import asyncio
import sys
from dataclasses import asdict

import pytest

import computer.music as music
import core.app_closer as app_closer
from computer.apps import App
from computer.games import GameLibrary
from computer.music import MusicPlayer
from config.settings import Routine, Settings
from core.assistant import Assistant
from core.routines import find_routine, is_list_request, name_problem
from core.tools import ToolBox, ToolError, ToolStatus
from interface.status_ring import AIState
from ui_helpers import send, shown, wait_for
from voice.trigger import find_command

MODEL = "qwen3.5:4b"
HOMEWORK = Routine("Homework mode")
MOVIE = Routine("Movie night")
SOME = [HOMEWORK, MOVIE, Routine("Rock & roll")]


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(app_closer, "CLOSE_SECONDS", 0.2)
    monkeypatch.setattr(app_closer, "EXIT_SECONDS", 0.2)
    monkeypatch.setattr(music, "START_SECONDS", 0.3)
    monkeypatch.setattr(music, "KEY_AFTER_SECONDS", 0.05)
    monkeypatch.setattr(music, "PAUSE_SECONDS", 0.01)


@pytest.fixture
def visited(monkeypatch):
    sites = []
    monkeypatch.setattr("webbrowser.open", lambda url: sites.append(url) or True)
    return sites


def run(routines, ollama, routine, text=None, answers=(True,) * 3):
    """Say `text`. Returns the reply, the finished history, and how often it asked."""
    events, asked, answers = {}, [], list(answers)

    async def confirm(request):
        asked.append(request)
        return answers.pop(0)

    async def go():
        settings = Settings(host=ollama.host, routines=[routine] if routine else [])
        assistant = Assistant(settings, ToolBox([]), routines=routines)
        stream = assistant.ask(
            text or f"Arc, {routine.name}", MODEL, confirm, lambda e: events.update({e.id: e})
        )
        reply = "".join([chunk.content async for chunk in stream])
        await assistant.close()
        return reply

    reply = asyncio.run(go())
    return reply, [(e.title, e.status) for e in events.values()], asked


@pytest.mark.parametrize("text, routine", [
    ("Arc, homework mode", HOMEWORK), ("Homework mode.", HOMEWORK), ("homework", None),
    ("home work mode", HOMEWORK), ("homeworks mode", HOMEWORK), ("homework routine", HOMEWORK),
    ("Start homework mode, please.", HOMEWORK), ("open my homework mode", HOMEWORK),
    ("It's movie night!", MOVIE), ("Hey Arc. Movie night.", MOVIE), ("movie night mode", MOVIE),
    ("let's do movie night", MOVIE), ("time for movie night", MOVIE),
    ("rock and roll", SOME[2]), ("open movie night", None), ("end homework mode", None),
    ("what is homework mode", None), ("is homework mode on", None), ("home mode", None),
    ("no homework mode", None), ("dark mode", None), ("when is movie night", None),
    ("help me with my homework", None), ("", None),
])
def test_phrases(text, routine):
    assert find_routine(text, SOME) is routine


def test_a_name_without_mode_works_both_ways():
    study = Routine("Study")
    assert find_routine("study", [study]) is find_routine("study mode", [study]) is study


@pytest.mark.parametrize("name", [
    "", "!!", "Game time", "game over", "clip that", "Why is my game lagging", "home work",
    "Homework routine", "stop", "list my routines",
    "show my clips", "my gaming stats", "How long have I played",
])
def test_names_that_are_refused(name):
    assert name_problem(name, [HOMEWORK])


def test_other_names_are_fine():
    assert all(not name_problem(n, [HOMEWORK]) for n in ("Bedtime", "Study 2", "Café mode"))


def test_everything_in_order(routines, ollama, desktop, started, visited, media):
    media.apps = {"Minecraft Launcher.exe": False}
    reply, history, asked = run(routines, ollama, Routine(
        "Homework", ["Notepad", "Hades II"], ["https://docs.google.com/x"],
        "Minecraft Launcher", ["spotify.exe", "discord.exe"],
    ))
    assert [r.step for r in asked] == [1, 2, 3]
    assert "the rest of the routine still runs" in asked[0].reason
    assert desktop.log == [("close", "Spotify Premium")]
    assert started == ["Notepad", "steam://rungameid/1"]
    assert visited == ["https://docs.google.com/x"]
    assert reply.startswith(
        "Closed Spotify. Opening Notepad, Hades II and docs.google.com. "
        "Minecraft Launcher is playing. "
    )
    assert history == [(title, ToolStatus.DONE) for title in (
        "Close Spotify", "Open Notepad", "Open Hades II", "Open https://docs.google.com/x",
        "Play music from Minecraft Launcher",
    )]
    assert ollama.requests == [], "the AI isn't needed"


def test_refusing_keeps_the_apps_and_runs_the_rest(routines, ollama, desktop, started):
    reply, _, asked = run(
        routines, ollama, Routine("X", ["Notepad"], close=["spotify.exe"]), answers=(True, False)
    )
    assert len(asked) == 2 and desktop.log == [] and started == ["Notepad"]
    assert reply == "Opening Notepad. I left your apps open."


def test_a_failure_is_told_and_does_not_stop_the_rest(routines, ollama, started, visited):
    reply, history, _ = run(
        routines, ollama, Routine("X", ["Gone", "Notepad"], ["file:///c:/x", "example.com"])
    )
    assert started == ["Notepad"] and visited == ["https://example.com"]
    assert reply.startswith("Opening Notepad and example.com. Nothing called “Gone” was found.")
    assert "is not a website address" in reply
    assert [s for _, s in history].count(ToolStatus.FAILED) == 2


def test_system_tools_never_run(routines, ollama, started):
    reply, _, _ = run(routines, ollama, Routine("X", ["Terminal"]))
    assert started == [] and "was found" in reply


def test_listing(routines, ollama):
    assert is_list_request("Arc, what routines do I have?")
    assert not is_list_request("make me a morning routine")
    assert "don't have any" in run(routines, ollama, None, "list my routines")[0]
    assert "You have Homework mode." in run(routines, ollama, HOMEWORK, "list my routines")[0]


@pytest.fixture
def player(desktop, media, started):
    class Launcher:
        def all(self):
            return [App("Spotify", "SpotifyAB.Music!Spotify"), App("Groove", "Player!App")]

        def start(self, app):
            started.append(app.name)

    return MusicPlayer(GameLibrary(Launcher(), list), desktop, media.sessions)


def test_music_that_plays_already_is_left_alone(player, media, desktop, started):
    media.apps = {"Chrome": False, "Spotify.exe": True}
    assert player.start("Spotify") == "Spotify was already playing."
    assert not (media.asked or desktop.log or started)


def test_music_is_found_by_its_id_and_resumed(player, media, started):
    media.apps = {"Chrome": False, "Player!App": False}
    assert player.start("Groove") == "Groove is playing."
    assert set(media.asked) == {"Player!App"} and started == []


def test_music_app_is_opened_first(player, media, started, desktop, monkeypatch):
    def start(app):
        started.append(app.name)
        media.apps["Spotify.exe"] = False

    monkeypatch.setattr(player._library._apps, "start", start)
    assert player.start("Spotify") == "Spotify is playing."
    assert started == ["Spotify"] and desktop.log == []


def test_play_key_only_when_nothing_else_could_react(player, media, desktop, monkeypatch):
    def press(action, times=1):
        desktop.log.append(action)
        media.apps["odd id"] = True

    monkeypatch.setattr(desktop, "press_media_key", press)
    assert player.start("Spotify") == "Spotify is playing." and desktop.log == ["play_pause"]
    desktop.log.clear()
    media.apps = {"Chrome": True}
    with pytest.raises(ToolError, match="didn't start playing"):
        player.start("Spotify")
    assert desktop.log == []


def test_music_that_does_not_start_is_not_claimed(player, media, desktop):
    media.apps, media.obeys = {"Spotify.exe": False}, False
    with pytest.raises(ToolError, match="didn't start playing"):
        player.start("Spotify")


def test_music_opens_even_if_windows_does_not_answer(player, started, monkeypatch):
    def fail(play=""):
        raise ToolError("no")

    monkeypatch.setattr(player, "_sessions", fail)
    with pytest.raises(ToolError, match="Spotify is open"):
        player.start("Spotify")
    assert started == ["Spotify"]


def test_settings_survive_saving_and_bad_values_do_not():
    routine = Routine("A", ["Word"], ["https://x.com"], "Spotify", ["chrome.exe"])
    assert Settings.from_dict(asdict(Settings(routines=[routine]))).routines == [routine]
    bad = [5, {}, {"name": " "}, {"name": "B", "apps": "x", "music": 3, "close": ["../a.exe", 1]}]
    assert Settings.from_dict({"routines": bad}).routines == [Routine("B")]
    assert Settings.from_dict({"routines": "x"}).routines == []


def test_misheard_arc_before_a_routine_gets_a_second_listen():
    assert find_command("Or homework mode.", check=lambda _: True) == "homework mode."
    assert find_command("Or homework mode.", check=lambda _: False) is None
    assert find_command("Or we could go home.", check=lambda _: True) is None


def test_in_the_window(app, window, ollama, started, visited):
    window.settings_button.click()
    panel, editor = window.settings_panel, window.settings_panel.editor
    wait_for(app, lambda: "spotify.exe" in panel.closes.boxes)
    panel.user_name.setText("Not saved yet")
    panel.new_routine.click()
    editor.save_button.click()
    assert "name" in editor.error.text()
    editor.name.setText("Homework mode")
    editor.save_button.click()
    assert "at least one" in editor.error.text()
    editor.app_choice.setCurrentIndex(editor.app_choice.findData("Notepad"))
    editor.app_choice.activated.emit(editor.app_choice.currentIndex())
    editor.site.setText("not a site")
    editor.save_button.click()
    assert "not a website" in editor.error.text() and not window.settings.routines
    editor.site.setText("example.com")  # saved without pressing Add
    editor.save_button.click()
    saved = [Routine("Homework mode", ["Notepad"], ["https://example.com"])]
    assert window._store.load().routines == saved
    assert panel.pages.currentIndex() == 0 and panel.user_name.text() == "Not saved yet"
    assert [b.text() for b in panel.routine_buttons] == ["Homework mode"]
    panel.save_button.click()
    assert window._store.load().routines == saved, "the other settings keep the routines"
    wait_for(app, lambda: window.ring.state is AIState.READY)

    send(window, "homework mode")
    wait_for(app, lambda: started and window.ring.state is AIState.READY)
    assert started == ["Notepad"] and visited == ["https://example.com"]
    assert shown(window)[-1][1].startswith("Opening Notepad and example.com.")

    window.settings_button.click()
    panel.routine_buttons[0].click()
    assert editor.name.text() == "Homework mode" and editor.apps.items == ["Notepad"]
    fields = editor.name.parentWidget()
    width = fields.minimumSizeHint().width()
    editor.sites.add("https://example.com/" + "w" * 200)
    editor.closes.fill(["w" * 90 + ".exe"], [])
    app.processEvents()
    assert fields.minimumSizeHint().width() <= max(width, 275), "the panel would be cut off"
    editor.delete_button.click()
    assert window.settings.routines, "deleting takes a second click"
    editor.delete_button.click()
    assert window._store.load().routines == [] and panel.routine_buttons == []


def test_by_voice(app, window, voice, fake_voice, started):
    window._save_routines([Routine("Homework mode", ["Notepad"])])
    fake_voice.heard = ["Arc, homework mode."]
    voice.press_mic()
    wait_for(app, lambda: any("Notepad" in s for s in fake_voice.said))
    assert started == ["Notepad"]


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_real_media_list():
    """Another program tells Windows that it can play, first paused and then playing."""
    import subprocess
    import time

    assert isinstance(music.media_sessions(), list)
    script = """
        $ErrorActionPreference = 'Stop'
        $p = [Windows.Media.Playback.MediaPlayer, Windows.Media, ContentType=WindowsRuntime]::new()
        $p.CommandManager.IsEnabled = $false
        $c = $p.SystemMediaTransportControls
        $c.IsEnabled = $c.IsPlayEnabled = $c.IsPauseEnabled = $true
        $c.DisplayUpdater.Type = 'Music'
        $c.DisplayUpdater.MusicProperties.Title = 'Test'
        $c.DisplayUpdater.Update()
        $c.PlaybackStatus = 'Paused'
        'ready'
        [Console]::In.ReadLine() | Out-Null
        $c.PlaybackStatus = 'Playing'
        [Console]::In.ReadLine() | Out-Null
    """
    process = subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-Command", script], text=True,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )

    def wait_until(playing):
        deadline = time.monotonic() + 15
        while True:
            found = music.media_sessions()
            if [s.playing for s in found] == [playing]:
                return found[0]
            assert time.monotonic() < deadline, found

    try:
        line = process.stdout.readline()
        assert line.strip() == "ready", line + process.stdout.read()
        session = wait_until(False)
        assert "powershell" in session.app.casefold()
        music.media_sessions(play=session.app)  # asking must not fail
        process.stdin.write("\n")
        process.stdin.flush()
        wait_until(True)
    finally:
        process.kill()
