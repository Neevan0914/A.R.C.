"""Counting playtime, and "Arc, how long have I played today?"."""

import json
import os
import sys
import time
from datetime import date, datetime

import pytest
from PySide6.QtCore import QPoint, QEvent
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QToolTip

from computer.games import Game, GameSpotter, epic_games, steam_games
from config.settings import Settings, SettingsStore
from core import playtime as playtime_module
from core.gaming_stats import NOW, GamingStats, find_stats_request, session_summary, spoken
from core.playtime import AWAY, INTERVAL, Playtime
from interface.stats_page import short
from interface.status_ring import AIState
from ui_helpers import send, shown, wait_for

NOON = datetime(2026, 12, 30, 12).timestamp()
HOUR = 3600
STEAM = r"D:\SteamLibrary\steamapps\common"


class Player:
    """Someone with a clock, playing or not."""

    def __init__(self, path=None):
        self.game, self.time = "", NOON
        self.playtime = Playtime(path, lambda: self.game, lambda: self.time)

    def play(self, game, seconds):
        self.game = game
        self.playtime.tick()
        for _ in range(int(seconds / INTERVAL)):
            self.time += INTERVAL
            self.playtime.tick()

    def totals(self):
        return {g.name: g.total() for g in self.playtime.games()}


@pytest.fixture
def player():
    return Player()


def ask(player, text):
    tool = GamingStats(player.playtime).tool_for(text)
    return tool and tool.run()


# Which game is in front


@pytest.mark.parametrize("path, title, name", [
    (STEAM + r"\Rainbow Six Siege\RainbowSix.exe", "", "Tom Clancy's Rainbow Six Siege"),
    (STEAM.upper() + r"\RAINBOW SIX SIEGE\RainbowSix.exe", "", "Tom Clancy's Rainbow Six Siege"),
    (STEAM + r"\Rainbow Six Siege 2\x.exe", "", "Rainbow Six Siege 2"),
    (STEAM + r"\wallpaper_engine\ui32.exe", "", ""),
    (r"D:\Games\Fortnite\FortniteGame\Binaries\Win64\F.exe", "", "Fortnite"),
    (r"C:\Program Files\Epic Games\UE_5.4\Engine\UnrealEditor.exe", "", ""),
    (r"C:\Program Files\Epic Games\Launcher\Portal\x.exe", "", ""),
    (r"C:\Riot Games\VALORANT\live\VALORANT-Win64-Shipping.exe", "", "VALORANT"),
    (r"C:\Riot Games\Riot Client\Riot Client.exe", "", ""),
    (r"C:\XboxGames\Minecraft for Windows\Content\Minecraft.Windows.exe", "", "Minecraft for Windows"),
    (r"C:\Users\n\AppData\Local\Roblox\Versions\v-1\RobloxPlayerBeta.exe", "Roblox", "Roblox"),
    (r"C:\jre\bin\javaw.exe", "Minecraft* 1.21.4 - Singleplayer", "Minecraft"),
    (r"C:\jre\bin\javaw.exe", "Minecraft Launcher", ""),
    (r"C:\jre\bin\javaw.exe", "Homework helper", ""),
    (r"C:\Stuff\cel.exe", "Celeste v1.4", "Celeste"),
    (r"C:\Stuff\cel.exe", "Celeste - Notes", ""),
    (r"C:\Windows\explorer.exe", "Celeste", ""),
    (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "Celeste", ""),
    ("", "", ""),
])
def test_which_game(desktop, path, title, name):
    games = [
        Game("Tom Clancy's Rainbow Six® Siege", folder="d:/steamlibrary/steamapps/common/Rainbow Six Siege"),
        Game("Fortnite", folder="D:\\Games\\Fortnite"), Game("Unknown place"),
    ]
    desktop.front = path, title
    assert GameSpotter(desktop, lambda: games).look("Celeste") == name


def test_the_lists_are_read_once_for_each_program(desktop):
    reads = []
    spotter = GameSpotter(desktop, lambda: reads.append(1) or [])
    desktop.front = STEAM + r"\Portal\portal.exe", ""
    assert [spotter.look() for _ in range(5)] == ["Portal"] * 5
    assert len(reads) == 1


def test_launchers_tell_the_folder(tmp_path):
    (tmp_path / "steamapps").mkdir()
    (tmp_path / "steamapps/appmanifest_1.acf").write_text(
        '"AppState"\n{\n "appid" "1"\n "name" "Hades II"\n "StateFlags" "4"\n "installdir" "Hades 2"\n}'
    )
    game, = steam_games(tmp_path)
    assert game.folder == str(tmp_path / "steamapps/common/Hades 2")
    (tmp_path / "a.item").write_text(json.dumps(
        {"DisplayName": "Fortnite", "AppName": "Fortnite", "InstallLocation": "D:\\Fortnite"}
    ))
    assert epic_games(tmp_path)[0].folder == "D:\\Fortnite"


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_the_real_window_in_front(app):
    import subprocess

    from computer.windows_api import WindowsDesktop

    desktop = WindowsDesktop()
    script = "import tkinter as tk; r = tk.Tk(); r.title('Celeste'); r.after(60000, r.destroy); r.mainloop()"
    other = subprocess.Popen([sys.executable, "-c", script])
    try:
        wait_for(app, lambda: "Celeste" in [w.title for w in desktop.windows()], 20)
        desktop.focus(next(w for w in desktop.windows() if w.title == "Celeste"))
        wait_for(app, lambda: desktop.in_front()[1] == "Celeste")
        assert os.path.basename(desktop.in_front()[0]).lower().startswith("python")
        spotter = GameSpotter(desktop)
        assert spotter.look("Celeste") == "Celeste" and spotter.look("Portal") == ""
        started = time.process_time()
        for _ in range(200):
            spotter.look("Celeste")
        # It happens every 15 seconds, so this is far below what a game could notice.
        assert (time.process_time() - started) / 200 < 0.005
    finally:
        other.kill()


# Counting


def test_playing_counts_and_a_short_break_does_too(player):
    player.play("Portal", 600)
    player.play("", 120)
    player.play("Portal", 600)
    assert player.totals() == {"Portal": 1320}
    player.play("", AWAY + 60)
    player.play("Portal", 300)
    assert player.totals() == {"Portal": 1620}
    game, = player.playtime.games()
    assert game.longest == 1320 and game.last == player.time


def test_sleeping_does_not_count(player):
    player.play("Portal", 600)
    player.time += 8 * HOUR
    player.play("Portal", 60)
    assert player.totals() == {"Portal": 660}
    player.time -= 30  # the clock was corrected
    player.playtime.tick()
    assert player.totals() == {"Portal": 660}


def test_two_games_and_midnight(player):
    player.time = datetime(2026, 12, 30, 23, 30).timestamp()
    player.play("Portal", HOUR)
    player.play("Hades II", 600)
    first, second = date(2026, 12, 30), date(2026, 12, 31)
    portal, hades = player.playtime.games()
    assert portal.total() == HOUR and hades.total() == 600
    assert portal.total(first, first) == pytest.approx(HOUR / 2, abs=INTERVAL)
    assert player.playtime.week()[-1] == (second, portal.total(second) + 600)
    assert len(player.playtime.week()) == 7


def test_it_is_saved_while_playing_and_loaded_again(tmp_path):
    path = tmp_path / "arc" / "playtime.json"
    player = Player(path)
    player.play("Pokémon", 240)
    assert not path.exists()
    player.play("Pokémon", 120)
    saved = Playtime(path, str).games()[0].total()
    assert 240 < saved <= 360
    player.play("", 15)  # looking away saves at once
    assert Playtime(path, str).games() == player.playtime.games()


@pytest.mark.parametrize("content", ["{", "{}", "7"])
def test_a_damaged_file_is_kept_aside(tmp_path, content):
    path = tmp_path / "playtime.json"
    path.write_text(content)
    assert Player(path).playtime.games() == []
    assert path.with_suffix(".damaged").read_text() == content


def test_nonsense_in_the_file_is_skipped(tmp_path):
    path = tmp_path / "playtime.json"
    good = {"name": "Portal", "days": {"2026-12-30": 60, "x": 5, "2026-12-29": "9", "2026-12-28": 1e9},
            "longest": True, "last": -4}
    path.write_text(json.dumps([
        good, 3, {"name": "A"}, {"name": 1, "days": {"2026-12-30": 60}}, {"name": "B", "days": {}},
    ]))
    game, = Player(path).playtime.games()
    assert (game.name, game.days, game.longest, game.last) == ("Portal", {"2026-12-30": 60}, 0, 0)


def test_the_thread_counts_and_survives_errors(monkeypatch):
    monkeypatch.setattr(playtime_module, "INTERVAL", 0.01)
    looks = []

    def look():
        looks.append(1)
        if len(looks) < 3:
            raise OSError("no")
        return "Portal"

    playtime = Playtime(None, look)
    playtime.start()
    playtime.start()
    deadline = time.monotonic() + 5
    while not playtime.games() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert playtime.counting and playtime.games()
    playtime.stop()
    count = len(looks)
    time.sleep(0.05)
    assert len(looks) == count and not playtime.counting


# Questions


@pytest.mark.parametrize("text, kind, game, when", [
    ("Arc, how long have I played today?", "played", "", "today"),
    ("how long have I been playing", "played", "", ""),
    ("How much have I played Fortnite this week?", "played", "Fortnite", "in the last 7 days"),
    ("how many hours do I have in Elden Ring", "played", "Elden Ring", ""),
    ("how much time have I spent on Hades II in total", "played", "Hades II", "in total"),
    ("how long have I been playing this game for", "played", NOW, ""),
    ("how much have I played this week so far", "played", "", "in the last 7 days"),
    ("how long did I play video games yesterday", "played", "", "yesterday"),
    ("show me my gaming stats", "played", "", ""),
    ("what's my playtime in Rocket League this month", "played", "Rocket League", "in the last 30 days"),
    ("Arc, what's my most played game?", "most", "", ""),
    ("which game did I play the most this week", "most", "", "in the last 7 days"),
    ("what games have I been playing", "played", "", ""),
    ("do I play too much?", "played", "", ""),
])
def test_questions(text, kind, game, when):
    request = find_stats_request(text)
    assert (request.kind, request.game, request.when) == (kind, game, when)


@pytest.mark.parametrize("text", [
    "how long should I play", "how long have I been playing with my dog", "game time", "game over",
    "how much did I spend on Fortnite", "how long is left on my timer", "why is my game lagging",
    "what should I play", "how long is Fortnite", "play some music", "what have I been playing",
])
def test_other_things_are_left_to_the_ai(text):
    assert find_stats_request(text) is None


def test_spending_time_on_something_else_is_for_the_ai(player):
    player.play("Portal", 600)
    assert ask(player, "how much time did I spend on homework") is None
    assert ask(player, "how much time did I spend on portal").startswith("You've been playing Portal")


def test_answers(player):
    assert "haven't counted any playtime" in ask(player, "how long have I played today")
    player.play("Portal", 2 * HOUR)
    player.time += 24 * HOUR
    player.play("Fortnite", HOUR)
    player.play("Hades II", 600)
    assert ask(player, "how long have I played today").startswith(
        "You played for 1 hour and 10 minutes today: Fortnite for 1 hour and Hades II for 10 minutes.\n\n"
    )
    assert ask(player, "how long did I play yesterday").startswith("You played Portal for 2 hours yesterday.")
    assert ask(player, "how long have I played fortnight").startswith(  # as it is often heard
        "In total, I've counted 1 hour of Fortnite since December 31, 2026. Your longest session was 1 hour."
    )
    assert ask(player, "how long have I played Portal today").startswith("You haven't played Portal today.")
    assert ask(player, "how long have I played this game").startswith("You've been playing Hades II for 10 minutes now.")
    assert ask(player, "what's my most played game").startswith(
        "Your most played game in total is Portal, with 2 hours since December 30, 2026. "
        "After that comes Fortnite, with 1 hour."
    )
    assert "haven't seen you play “chess”" in ask(player, "how long have I played chess")
    overview = ask(player, "my gaming stats")
    assert "3 hours and 10 minutes in the last 7 days" in overview and "Today it was 1 hour and 10" in overview


def test_a_name_that_could_be_two_games(player):
    player.play("Portal", 60)
    player.play("Portal 2", 60)
    from core.tools import ToolError

    assert ask(player, "how long have I played Portal 2").startswith("You've been playing Portal 2")
    player.play("Hades", 60)
    player.play("Hades II", 60)
    player.playtime.remove(["Hades"])
    player.play("Hades III", 60)
    with pytest.raises(ToolError, match="more than one"):
        ask(player, "how many hours do I have in Hades")


@pytest.mark.parametrize("seconds, long, brief", [
    (10, "less than a minute", "under 1 min"), (60, "1 minute", "1 min"),
    (3600, "1 hour", "1 h"), (3599, "1 hour", "1 h"), (7500, "2 hours and 5 minutes", "2 h 5 min"),
    (90000 * 60, "1,500 hours", "1,500 h"), (100 * 3600 + 60, "100 hours and 1 minute", "100 h"),
])
def test_lengths(seconds, long, brief):
    assert spoken(seconds) == long and short(seconds) == brief


def test_game_over_tells_how_long(player):
    began = player.time
    assert session_summary(player.playtime, began) == ""
    player.play("Portal", HOUR)
    assert session_summary(player.playtime, began).startswith("You played Portal for 1 hour. ")
    assert session_summary(player.playtime, player.time + 1) == ""  # an earlier session


# In the window


def talk(app, window, text):
    count = len(shown(window))
    send(window, text)
    wait_for(app, lambda: len(shown(window)) == count + 2 and window.ring.state is AIState.READY)
    return shown(window)[-1][1]


@pytest.fixture
def played(window):
    """The window, after three days of playing."""
    clock = [time.time() - 2 * 86400]
    playtime = window.playtime
    playtime._now, playtime._look = lambda: clock[0], lambda: name
    for name, minutes in (("Portal", 90), ("Hades II", 30), ("Portal", 45)):
        playtime.tick()
        for _ in range(minutes):
            clock[0] += 60
            playtime.tick()
        clock[0] += 86400 - minutes * 60
    clock[0] = time.time()
    return window


def test_asking_in_the_window(app, played, ollama):
    reply = talk(app, played, "Arc, what's my most played game?")
    assert "Portal, with 2 hours and 15 minutes" in reply and not ollama.requests
    talk(app, played, "is that a lot?")
    assert "2 hours and 15 minutes" in json.dumps(ollama.requests[-1]["messages"])


def test_the_page(app, played, tmp_path):
    played.settings_button.click()
    panel = played.settings_panel
    panel.stats_button.click()
    page = panel.stats_page
    assert panel.pages.currentWidget() is page
    assert [row.text.text() for row in page.rows] == ["Portal", "Hades II"]
    assert page.total.value.text() == page.week.value.text() == "2 h 45 min"
    app.processEvents()
    chart = page.chart
    tip = QHelpEvent(QEvent.Type.ToolTip, QPoint(chart.width() - 3, 50), chart.mapToGlobal(QPoint(0, 0)))
    QApplication.sendEvent(chart, tip)
    today = datetime.now()
    assert QToolTip.text().startswith(f"{today:%A, %B} {today.day}: ")
    page.rows[1].delete_button.click()
    assert len(played.playtime.games()) == 2
    page.rows[1].delete_button.click()
    assert [g.name for g in Playtime(tmp_path / "playtime.json", str).games()] == ["Portal"]
    for _ in range(3):
        page.delete_all.click()
    assert played.playtime.games() == [] and page.empty.isVisible() and not page.summary.isVisible()
    page.back.click()
    assert panel.pages.currentIndex() == 0


def test_a_failed_delete_is_told(app, played, monkeypatch):
    def full(*_):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", full)
    played._delete_playtime(["Portal"])
    page = played.settings_panel.stats_page
    assert "nothing was deleted" in page.error.text() and len(page.rows) == 2


def test_turning_it_off_and_on(app, window):
    assert window.playtime.counting
    window._save_settings(Settings(host=window.settings.host, count_playtime="off"))
    assert not window.playtime.counting
    assert "turned off in Settings" in talk(app, window, "my gaming stats")
    window._save_settings(Settings(host=window.settings.host))
    assert window.playtime.counting


def test_closing_keeps_counting_when_asked_to(app, window, fake_voice):
    window._save_settings(Settings(host=window.settings.host, count_playtime="always"))
    window.close()
    assert window.background.active and window.playtime.counting and not window.isVisible()
    assert "counting how long you play" in window.background.tray.toolTip()
    window._quit_if_done()  # as after the last reminder
    assert window.background.active


def test_closing_normally_quits_and_saves(app, played, tmp_path):
    played.playtime._changed = True
    (tmp_path / "playtime.json").unlink(missing_ok=True)
    played.close()
    assert not played.background.active and not played.playtime.counting
    assert (tmp_path / "playtime.json").exists()


@pytest.mark.parametrize("saved, used", [("always", "always"), ("x", "open"), (None, "open"), ([], "open")])
def test_the_setting(tmp_path, saved, used):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"count_playtime": saved}))
    assert SettingsStore(path).load().count_playtime == used
