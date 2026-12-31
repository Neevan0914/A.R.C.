import asyncio
import json
import sys
from dataclasses import replace

import pytest

import core.app_closer as app_closer
from computer.games import epic_games, steam_games
from config.settings import Settings
from core.assistant import Assistant
from core.game_mode import Phrase, find_phrase
from core.ollama_client import OllamaClient, OllamaError
from core.tools import ToolBox, ToolStatus
from interface.status_ring import AIState
from ui_helpers import send, shown, wait_for

MODEL = "qwen3.5:4b"


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(app_closer, "CLOSE_SECONDS", 0.2)
    monkeypatch.setattr(app_closer, "EXIT_SECONDS", 0.2)


def play(mode, ollama, text="game time", answers=(True,) * 3, **settings):
    """Say `text`. Returns the reply, the finished history, and how often it asked."""
    events, asked, answers = {}, [], list(answers)

    async def confirm(request):
        asked.append(request)
        return answers.pop(0)

    async def run():
        assistant = Assistant(Settings(host=ollama.host, **settings), ToolBox([]), mode)
        stream = assistant.ask(text, MODEL, confirm, lambda e: events.update({e.id: e}))
        reply = "".join([chunk.content async for chunk in stream])
        if find_phrase(text):
            assert not assistant.conversation.build_prompt("s", [], 4096)[1:]
        await assistant.close()
        return reply

    reply = asyncio.run(run())
    return reply, [(e.title, e.status) for e in events.values()], asked


@pytest.mark.parametrize("text", [
    "game time", "Game time.", "Arc, game time", "Hey Arc. Game time!", "it's game time",
    "gametime", "gaming time", "game mode", "Start game mode", "turn on game mode",
])
def test_game_time_phrases(text):
    assert find_phrase(text) == Phrase(True)


@pytest.mark.parametrize("text, name", [
    ("game time with Hades II.", "Hades II"), ("Game time, rocket league", "rocket league"),
    ("Arc, game time: Minecraft", "Minecraft"),
])
def test_game_named_in_the_phrase(text, name):
    assert find_phrase(text) == Phrase(True, name)


@pytest.mark.parametrize("text", [
    "game over", "Arc, game over.", "end game mode", "turn off game mode", "game mode off",
    "game time is over",
])
def test_game_over_phrases(text):
    assert find_phrase(text) == Phrase(False)


@pytest.mark.parametrize("text", [
    "what is game mode", "when is game time tonight", "the game time was great", "game",
    "is it game over for me?", "game mode settings", "open a game",
])
def test_other_sentences_go_to_the_ai(text):
    assert find_phrase(text) is None


def test_everything_in_order(game, ollama, desktop, started):
    ollama.loaded = {MODEL: 5 * 1024**3, "other:1b": 1}
    reply, history, asked = play(game, ollama, game="Hades II", game_close=["spotify.exe"])
    assert [r.step for r in asked] == [1, 2, 3] and asked[0].title == "Close Spotify"
    assert desktop.log == [("close", "Spotify Premium")]
    assert ollama.loaded == {"other:1b": 1}, "only A.R.C.'s own model is unloaded"
    assert started == ["steam://rungameid/1"]
    assert reply.startswith(
        "Closed Spotify. The AI is unloaded, which frees about 5.0 GB. "
        "Asked Windows to start Hades II. "
    )
    assert history == [(title, ToolStatus.DONE) for title in (
        "Close Spotify", "Unload the AI", "Start Hades II",
    )]
    assert game.active and game.game_opened


def test_refusing_keeps_the_apps_and_still_starts_the_game(game, ollama, desktop, started):
    reply, _, asked = play(
        game, ollama, answers=(True, True, False), game="Hades II", game_close=["spotify.exe"]
    )
    assert len(asked) == 3 and desktop.log == [] and started
    assert "I left your apps open." in reply


def test_nothing_to_close_asks_nothing(game, ollama, desktop):
    _, history, asked = play(game, ollama, game="Hades II", game_close=["discord.exe"])
    assert asked == [] and desktop.log == [] and len(history) == 2


def test_misheard_game_changes_nothing(game, ollama, desktop, started):
    ollama.loaded = {MODEL: 1}
    reply, _, asked = play(game, ollama, "game time with Heidi", game_close=["spotify.exe"])
    assert "Nothing called “Heidi” was found." in reply and "haven't changed anything" in reply
    assert not (asked or desktop.log or started or game.active) and ollama.loaded


def test_reply_is_honest_about_apps_that_stay(game, ollama, desktop):
    desktop.titles += ["Chat - Discord"]
    desktop.programs["Chat - Discord"] = "discord.exe"
    desktop.stubborn = {"Untitled - Notepad"}
    desktop.background = {"discord.exe"}
    reply, _, _ = play(
        game, ollama, game_close=["notepad.exe", "discord.exe", "spotify.exe"]
    )
    assert "Closed Spotify." in reply
    assert "Discord is still running in the background." in reply
    assert "Notepad is still open, perhaps to ask about unsaved work." in reply


def test_windows_and_ollama_are_never_closed(game, ollama, desktop):
    desktop.programs = {"Untitled - Notepad": "explorer.exe", "Spotify Premium": "ollama app.exe"}
    play(game, ollama, game_close=["explorer.exe", "ollama app.exe"])
    assert desktop.log == [] and game.choices()[2] == []


def test_a_window_opened_after_the_question_is_not_closed(game, ollama, desktop, monkeypatch):
    original = game.closer._close_windows

    def close(targets):
        desktop.titles.append("Second song")
        desktop.programs["Second song"] = "spotify.exe"
        return original(targets)

    monkeypatch.setattr(game.closer, "_close_windows", close)
    play(game, ollama, game_close=["spotify.exe"])
    assert desktop.log == [("close", "Spotify Premium")]


def test_unload_failure_does_not_stop_the_game(game, ollama, started, monkeypatch):
    async def fail(*_):
        raise OllamaError("Ollama did not respond.")

    monkeypatch.setattr(OllamaClient, "unload", fail)
    reply, history, _ = play(game, ollama, game="Hades II")
    assert reply == "Ollama did not respond. Asked Windows to start Hades II."
    assert [status for _, status in history] == [ToolStatus.FAILED, ToolStatus.DONE]


def test_unload_is_checked(ollama):
    def unload(host=ollama.host):
        async def run():
            client = OllamaClient(host)
            try:
                return await client.unload(MODEL, seconds=0.2)
            finally:
                await client.close()

        return asyncio.run(run())

    assert unload() is None and ollama.unloaded == []
    ollama.loaded, ollama.unloads = {MODEL: 1}, False
    with pytest.raises(OllamaError, match="not unloaded"):
        unload()
    with pytest.raises(OllamaError, match="Can't reach"):
        unload("http://127.0.0.1:1")


def test_ai_makes_room_again_during_a_game(game, ollama):
    play(game, ollama)
    play(game, ollama, "hi")
    assert ollama.requests[-1]["keep_alive"] == "30s"
    assert "Game mode is off" in play(game, ollama, "game over")[0]
    play(game, ollama, "hi")
    assert ollama.requests[-1]["keep_alive"] == "10m"


def test_choices(game):
    assert game.choices() == (
        ["Hades II", "Rocket League"], ["Minecraft Launcher", "Notepad"],
        ["notepad.exe", "spotify.exe"],
    )


def test_steam_games(tmp_path):
    steam, other = tmp_path / "Steam", tmp_path / "Games"
    for folder in (steam, other):
        (folder / "steamapps").mkdir(parents=True)
    (steam / "steamapps/libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n "0"\n {\n  "path"  "%s"\n }\n}' % str(other).replace("\\", "\\\\")
    )

    def manifest(folder, number, name, flags="4"):
        (folder / f"steamapps/appmanifest_{number}.acf").write_text(
            f'"AppState"\n{{\n "appid" "{number}"\n "name" "{name}"\n "StateFlags" "{flags}"\n'
            ' "UserConfig"\n {\n  "name" "wrong"\n }\n}'
        )

    manifest(steam, 1, "Hades II")
    manifest(steam, 228980, "Steamworks Common Redistributables")
    manifest(other, 2, "Portal", "6")
    manifest(other, 3, "Still downloading", "1026")
    assert {(g.name, g.url) for g in steam_games(steam)} == {
        ("Hades II", "steam://rungameid/1"), ("Portal", "steam://rungameid/2"),
    }
    assert steam_games(tmp_path / "missing") == [] == steam_games(None)


def test_epic_games(tmp_path):
    for i, data in enumerate([
        {"DisplayName": "Fortnite", "AppName": "Fortnite", "AppCategories": ["public", "games"]},
        {"DisplayName": "Engine", "AppName": "UE_5", "AppCategories": ["engines"]},
        {"DisplayName": "Half", "AppName": "Half", "bIsIncompleteInstall": True},
        {"DisplayName": "Odd", "AppName": "x&calc.exe"},
        ["not a game"],
    ]):
        (tmp_path / f"{i}.item").write_text(json.dumps(data))
    (tmp_path / "broken.item").write_text("{")
    assert [(g.name, g.url) for g in epic_games(tmp_path)] == [
        ("Fortnite", "com.epicgames.launcher://apps/Fortnite?action=launch&silent=true")
    ]


def test_bad_settings_are_ignored():
    loaded = Settings.from_dict({"game": 5, "game_close": ["Chrome.EXE", "..\\x.exe", 3, "cmd"]})
    assert loaded.game == "" and loaded.game_close == ["chrome.exe"]


def test_in_the_window(app, window, ollama, started):
    window.settings_button.click()
    panel = window.settings_panel
    wait_for(app, lambda: "spotify.exe" in panel.closes.boxes)
    panel.game.setCurrentIndex(panel.game.findData("Rocket League"))
    panel.closes.boxes["spotify.exe"].setChecked(True)
    panel.save_button.click()
    assert window._store.load().game == "Rocket League"
    assert window._store.load().game_close == ["spotify.exe"]
    send(window, "game time")
    for step in (1, 2, 3):
        card = window.confirm_card
        wait_for(app, lambda: card.isVisible() and card.step.text() == f"Confirmation {step} of 3"
                 and card.confirm_button.isEnabled())
        card.confirm_button.click()
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert started == ["steam://rungameid/252950"]
    assert shown(window)[-1][1].startswith("Closed Spotify.")
    wait_for(app, window.isMinimized)
    assert window.model_label.text() == "Game mode"
    window.come_to_front()
    send(window, "game over")
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert window.model_label.text() == MODEL and not window.isMinimized()


def test_spoken_reply(app, window, ollama, fake_voice, voice):
    fake_voice.heard = ["Arc, game time."]
    voice.press_mic()
    wait_for(app, lambda: any("AI" in s for s in fake_voice.said))
    assert "Pick a game in Settings" in " ".join(shown(window)[-1])


@pytest.mark.parametrize("by_voice", [False, True])
def test_steps_aside_for_the_clip_listener(
    app, window, ollama, voice, fake_voice, started, by_voice
):
    window.settings = window.bridge._assistant.settings = replace(
        window.settings, game="Hades II", clip_when_closed=True
    )
    if by_voice:
        fake_voice.heard = ["Arc, game time."]
        voice.press_mic()
    else:
        send(window, "game time")
    wait_for(app, lambda: window.background.active)
    assert started == ["steam://rungameid/1"] and not window.isVisible()
    assert voice._speaker is None, "the speech models must be unloaded"
    assert not by_voice or "Hades" in " ".join(fake_voice.said), "it finishes speaking first"
    window.come_to_front()
    assert window.model_label.text() == "Game mode"


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_real_window_is_closed(tmp_path):
    """Opens a real window of another program and closes it with A.R.C.'s own code."""
    import subprocess
    import time

    from computer.games import store_games
    from computer.windows_api import WindowsDesktop

    assert isinstance(store_games(), list)
    code = "import tkinter as t; r = t.Tk(); r.title('ARC test window'); r.mainloop()"
    process = subprocess.Popen([sys.executable, "-c", code])
    try:
        desktop, deadline = WindowsDesktop(), time.monotonic() + 20
        while not (found := [w for w in desktop.windows() if w.title == "ARC test window"]):
            assert time.monotonic() < deadline
            time.sleep(0.1)
        program = desktop.program(found[0])
        assert program.startswith("python") and program in desktop.running([program])
        app_closer.AppCloser(desktop)._close_windows({program: found})
        assert process.wait(10) == 0
    finally:
        process.kill()
