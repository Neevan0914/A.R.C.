import asyncio
import os
import sys
import threading
import time
from collections import namedtuple
from dataclasses import replace

import psutil
import pytest

import computer.performance as performance
from computer.performance import (
    ENGINES, GB, GRAPHICS_MEMORY, PRIVATE_MEMORY, Counters, Nvidia, PerformanceMeter, Program,
    find_game, graphics_memory, graphics_use, private_memory,
)
from computer.windows_api import Window
from config.settings import Settings
from core.assistant import Assistant
from core.performance import causes, explain, is_lag_question
from core.tools import ToolBox, ToolError, ToolStatus
from interface.status_ring import AIState
from ui_helpers import send, shown, wait_for


@pytest.mark.parametrize("text", [
    "why is my game lagging", "Why is my game lagging?", "Arc, why is my game lagging?",
    "why's my game so laggy", "Why is the game stuttering so much?", "why is my game legging",
    "why is Rocket League lagging", "why is it lagging?", "why am I lagging right now",
    "why is my computer so slow", "why is my laptop running slow?", "why is everything slow",
    "my game is lagging", "why do I have low fps", "why is my fps so bad", "why is there lag",
    "what's making my game lag?", "what is causing the lag", "what's using all my RAM?",
    "what's eating my graphics card", "performance check", "check my performance",
    "why is this game running so badly",
])
def test_questions(text):
    assert is_lag_question(text)


@pytest.mark.parametrize("text", [
    "why is the sky blue", "why is my internet lagging", "why is my dog freezing",
    "why am I freezing", "what is lag", "why is time so slow", "how's my battery?",
    "why was my game lagging yesterday", "write a story about a game lagging",
    "what's using the printer", "close my game", "why is my essay so bad",
])
def test_other_sentences_go_to_the_ai(text):
    assert not is_lag_question(text)


def keys(reading):
    return [key for key, _ in causes(reading)]


def other(reading, name):
    return next(p for p in reading.others if p.name == name)


def test_nothing_wrong(reading):
    reply = explain(reading)
    assert keys(reading) == []
    assert reply.startswith("Nothing is running out right now. Besides Hades II, Chrome uses "
                            "the most memory, 2.5 GB. If you play online")
    assert ("In numbers: processor 40%, memory 9.0 GB of 15.7 GB, graphics card 70% at 70 "
            "degrees Celsius.") in reply
    assert "wasn't in front" not in reply
    assert "wasn't in front" in explain(replace(reading, game_in_front=False))
    assert "One processor core" in explain(replace(reading, busiest_core=99))


def test_memory(reading):
    reading.ram_used = 15 * GB
    assert explain(reading).startswith(
        "Memory is nearly full, at 15.0 GB of 15.7 GB. Besides Hades II, the biggest users "
        "are Chrome with 2.5 GB and A.R.C. itself with 1.0 GB. Closing Chrome would help."
    )


def test_the_game_itself_is_too_much(reading):
    reading.gpu, reading.cpu = 99, 93
    assert keys(reading) == ["cpu", "gpu"]
    reply = explain(reading)
    assert "mostly Hades II" in reply and "Also: the graphics card is 99% busy" in reply


def test_another_program_is_too_much(reading):
    reading.gpu = 97
    other(reading, "chrome.exe").gpu = 30
    assert causes(reading) == [("gpu_shared", "The graphics card is 97% busy, and Chrome uses "
                                "30%. Closing Chrome would help.")]


def test_never_suggests_closing_windows(reading):
    reading.cpu = 95
    other(reading, "msmpeng.exe").cpu = 40
    text = causes(reading)[0][1]
    assert "Windows Defender uses 40% of it" in text and "let it finish" in text
    assert "Closing Windows" not in text


def test_admits_when_it_is_the_problem(reading):
    reading.nvidia = replace(reading.nvidia, used=7.8 * GB)
    other(reading, "ollama.exe").vram = 3 * GB
    text = causes(reading)[0][1]
    assert "My own AI holds about 3.0 GB of it" in text and "Arc, game time" in text


def test_laptop_reasons_come_first(reading):
    reading.on_battery, reading.gpu = True, 99
    reading.nvidia = replace(reading.nvidia, celsius=87, too_hot=True)
    assert keys(reading) == ["battery", "heat", "gpu"]
    reading.gpu = 5
    assert keys(reading) == ["battery"], "an idle card isn't held back by heat"
    reading.wrong_card = True
    assert "built-in graphics" in causes(reading)[1][1]


def test_without_a_game_or_a_graphics_card(reading):
    reading.game = reading.gpu = reading.nvidia = None
    reply = explain(reading)
    assert "I don't see a game at work" in reply and "couldn't read the graphics card" in reply


def engine(pid, card, number, kind="3D"):
    return f"pid_{pid}_luid_0x00000000_0x{card}_phys_0_eng_{number}_engtype_{kind}"


def test_graphics_counters():
    use = graphics_use([
        (engine(1, "A", 0), 60.0), (engine(2, "A", 0), 25.0),
        (engine(1, "A", 3, "Copy"), 10.0), (engine(1, "B", 0), 5.0), ("nonsense", 9.0),
    ])
    first, second = "0x00000000_0xA", "0x00000000_0xB"
    assert use == {first: {0: 85.0, 1: 60.0, 2: 25.0}, second: {0: 5.0, 1: 5.0}}
    assert graphics_memory([(f"pid_7_luid_{first}_phys_0", 100.0)]) == {first: {7: 100.0}}
    assert private_memory([("chrome:12", 5.0), ("_Total", 9.0)]) == {12: 5.0}


def test_which_program_is_the_game():
    programs = {n: Program(n, gpu=g) for n, g in [
        ("chrome.exe", 80), ("wallpaper64.exe", 50), ("javaw.exe", 40), ("small.exe", 3),
    ]}
    steam = r"D:\SteamLibrary\steamapps\common\Thing\{}"
    paths = {"wallpaper64.exe": steam.format("wallpaper64.exe")}
    assert find_game(programs, paths, set(programs)) == "javaw.exe"
    assert find_game(programs, paths, {"chrome.exe"}) == "", "a game has a window"
    paths["small.exe"] = steam.format("small.exe")
    assert find_game(programs, paths, set(programs)) == "small.exe"


@pytest.fixture
def fake_pc(desktop, monkeypatch):
    """A laptop with two graphics cards, and a game on the second."""
    Times, Memory = namedtuple("T", "user system"), namedtuple("M", "rss")

    class Process:
        def __init__(self, pid, name, path, busy):
            self.pid, self._name, self._path, self.busy, self.spent = pid, name, path, busy, 0

        def name(self):
            return self._name

        def exe(self):
            if not self._path:
                raise psutil.AccessDenied(self.pid)
            return self._path

        def memory_info(self):
            return Memory(self.pid * 1e6)

        def cpu_times(self):
            self.spent += self.busy
            return Times(self.spent, 0)

    processes = [
        Process(0, "System Idle Process", "", 9),
        Process(10, "Game.exe", r"C:\Program Files\Epic Games\Game\Game.exe", 0.02),
        Process(11, "chrome.exe", r"C:\Program Files\Google\chrome.exe", 0.01),
        Process(12, "chrome.exe", r"C:\Program Files\Google\chrome.exe", 0),
        Process(13, "secret.exe", "", 0),
    ]
    counters = {
        ENGINES: [(engine(11, "A", 0), 20.0), (engine(10, "B", 0), 90.0), (engine(12, "B", 0), 4.0)],
        GRAPHICS_MEMORY: [("pid_12_luid_0x00000000_0xB_phys_0", 50.0)],
        PRIVATE_MEMORY: [("chrome:11", 7.0)],
    }
    monkeypatch.setattr(performance, "SECONDS", 0.1)
    monkeypatch.setattr(psutil, "process_iter", lambda: iter(processes))
    monkeypatch.setattr(Counters, "read", lambda self, path: counters.get(path, []))
    monkeypatch.setattr(desktop, "windows", lambda: [
        Window(1, "Some Game (64-bit, DX12)", 10), Window(2, "News", 11),
    ])
    monkeypatch.setattr(desktop, "process_in_front", lambda: 10)
    cards = []
    monkeypatch.setattr(performance, "read_nvidia", lambda: cards.pop(0) if cards else None)
    return desktop, cards, counters


def test_reading_a_laptop(fake_pc):
    desktop, cards, _ = fake_pc
    cards += [Nvidia(90, 4 * GB, 8 * GB, 86, True), Nvidia(91, 4 * GB, 8 * GB, 87, False)]
    r = PerformanceMeter(desktop).read()
    assert (r.game.name, r.game.label, r.game.gpu, r.gpu) == ("game.exe", "Some Game", 90, 94)
    assert r.game_in_front and not r.wrong_card and r.game.cpu > 0
    chrome = other(r, "chrome.exe")
    assert (chrome.gpu, chrome.vram, chrome.ram) == (4, 50, 7 + 12e6)
    assert other(r, "secret.exe").kind == "windows", "nothing is known about it"


def test_heat_has_to_last(fake_pc):
    desktop, cards, _ = fake_pc
    hot = Nvidia(90, 4 * GB, 8 * GB, 86, True)
    cards += [replace(hot, too_hot=False), hot]
    assert not PerformanceMeter(desktop).read().nvidia.too_hot
    cards += [hot, hot]
    assert PerformanceMeter(desktop).read().nvidia.too_hot


def test_game_on_the_wrong_card(fake_pc):
    desktop, cards, counters = fake_pc
    cards += [Nvidia(0, 0, 8 * GB, 40, False)] * 2
    assert PerformanceMeter(desktop).read().wrong_card
    counters.clear()
    r = PerformanceMeter(desktop).read()
    assert r.gpu is None and r.game.name == "game.exe", "found by its folder"


def test_reading_this_computer(desktop, monkeypatch):
    monkeypatch.setattr(performance, "SECONDS", 1.0)
    done = threading.Event()

    def work():
        while not done.is_set():
            sum(range(1000))

    threading.Thread(target=work, daemon=True).start()
    try:
        r = PerformanceMeter(desktop).read()
    finally:
        done.set()
    me = other(r, "a.r.c.")
    assert me.cpu * psutil.cpu_count() > 30 and me.ram > 20e6 and me.kind == "self"
    assert 0 < r.cpu <= 100 and explain(r)


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_real_windows_counters():
    from computer.windows_api import WindowsDesktop

    counters = Counters([PRIVATE_MEMORY, ENGINES, r"\No Such Thing(*)\At All"])
    time.sleep(0.2)
    counters.collect()
    mine = private_memory(counters.read(PRIVATE_MEMORY))[os.getpid()]
    assert 5e6 < mine <= psutil.Process().memory_info().rss * 1.1
    assert isinstance(counters.read(ENGINES), list)
    assert counters.read(r"\No Such Thing(*)\At All") == []
    counters.close()
    assert isinstance(WindowsDesktop.process_in_front(), int)
    print(explain(PerformanceMeter().read()))


def test_answer_without_the_ai(ollama, tools):
    async def run():
        assistant, events = Assistant(Settings(host=ollama.host), ToolBox(tools)), []

        async def ask(text):
            stream = assistant.ask(text, "qwen3.5:4b", None, events.append)
            return "".join([chunk.content async for chunk in stream])

        reply = await ask("Why is my game lagging?")
        assert ollama.requests == [], "the AI must stay out of the game's memory"
        await ask("close it then")
        await assistant.close()
        return reply, events

    reply, events = asyncio.run(run())
    assert reply.startswith("Nothing is running out")
    assert [e.status for e in events] == [ToolStatus.RUNNING, ToolStatus.DONE]
    question, call, result, answer = ollama.requests[0]["messages"][-5:-1]
    assert call["tool_calls"][0]["function"]["name"] == result["tool_name"] == "check_performance"
    assert question["content"] == "Why is my game lagging?" and answer["content"] == reply


def test_failure_is_said(ollama, tools, monkeypatch):
    def fail(_):
        raise ToolError("Windows said no.")

    monkeypatch.setattr("computer.toolset.explain", fail)

    async def run():
        assistant = Assistant(Settings(host=ollama.host), ToolBox(tools))
        stream = assistant.ask("performance check", "", None, lambda _: None)
        return "".join([chunk.content async for chunk in stream])

    assert asyncio.run(run()) == "Windows said no."


def test_in_the_window(app, window, ollama, voice, fake_voice):
    send(window, "why is my game lagging?")
    wait_for(app, lambda: len(shown(window)) == 2 and window.ring.state is AIState.READY)
    assert shown(window)[-1][1].startswith("Nothing is running out")
    assert [e.title.text() for e in window.history.entries.values()] == [
        "Check what slows things down"
    ]
    fake_voice.heard = ["Arc, why is my game lagging?"]
    voice.press_mic()
    wait_for(app, lambda: any("running out" in said for said in fake_voice.said))
    assert ollama.requests == []
