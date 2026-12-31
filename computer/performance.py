"""Measures what the processor, memory and graphics card are busy with, and with whose work.

It only looks. Windows' own performance counters say which program uses the graphics
card, as Task Manager does. NVIDIA's driver adds its temperature and memory size.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from computer.windows_api import WindowsDesktop

SECONDS = 2.0
MB, GB = 1024**2, 1024**3

ENGINES = r"\GPU Engine(*)\Utilization Percentage"
GRAPHICS_MEMORY = r"\GPU Process Memory(*)\Dedicated Usage"
PRIVATE_MEMORY = r"\Process V2(*)\Working Set - Private"
_ENGINE = re.compile(r"pid_(\d+)_luid_(0x\w+_0x\w+)_phys_(\d+)_eng_(\d+)", re.IGNORECASE)
_HELD = re.compile(r"pid_(\d+)_luid_(0x\w+_0x\w+)_phys_", re.IGNORECASE)

# Kinds of program. They decide what may be said about one: nobody should be told to
# close a part of Windows.
APP, WINDOWS, AI, SELF = "app", "windows", "ai", "self"

_WINDOWS_PARTS = {
    "msmpeng.exe": "Windows Defender", "searchindexer.exe": "Windows Search",
    "tiworker.exe": "Windows Update", "trustedinstaller.exe": "Windows Update",
    "mousocoreworker.exe": "Windows Update", "dwm.exe": "the Windows desktop",
    "explorer.exe": "File Explorer", "svchost.exe": "Windows services", "system": "Windows",
    "memcompression": "Windows' compressed memory", "memory compression":
    "Windows' compressed memory", "registry": "Windows", "csrss.exe": "Windows",
}
_AI_PROGRAMS = {"ollama.exe", "ollama app.exe", "ollama_llama_server.exe", "llama-server.exe"}
# Programs that use the graphics card, or are installed where games are, but aren't one.
NOT_GAMES = {
    "chrome.exe", "msedge.exe", "msedgewebview2.exe", "firefox.exe", "opera.exe", "brave.exe",
    "vivaldi.exe", "arc.exe", "discord.exe", "spotify.exe", "steam.exe", "steamwebhelper.exe",
    "epicgameslauncher.exe", "epicwebhelper.exe", "obs64.exe", "vlc.exe", "code.exe",
    "wallpaper32.exe", "wallpaper64.exe", "nvidia app.exe", "nvidia overlay.exe",
    "ms-teams.exe", "whatsapp.exe", "riotclientservices.exe", "battle.net.exe", "eadesktop.exe",
}
# Where launchers install games, each in a folder with the game's name.
GAME_FOLDERS = re.compile(
    r"\\(?:steamapps\\common|epic games(?!\\(?:launcher\\|epic online|ue_))|xboxgames"
    r"|riot games(?!\\riot client\\)|ea games|gog games|gog galaxy\\games"
    r"|ubisoft game launcher\\games)\\([^\\]+)\\", re.IGNORECASE
)


@dataclass
class Program:
    name: str  # such as chrome.exe
    kind: str = APP
    label: str = ""  # for a part of Windows, or the game's own title
    cpu: float = 0.0  # percent of the whole processor
    ram: float = 0.0  # bytes
    gpu: float = 0.0  # percent of the graphics card the game is on
    vram: float = 0.0  # bytes


@dataclass(frozen=True)
class Nvidia:
    percent: float
    used: float
    total: float
    celsius: int
    too_hot: bool  # it is slowing itself down because of its temperature


@dataclass
class Reading:
    cpu: float
    busiest_core: float
    ram_used: float
    ram_total: float
    on_battery: bool = False
    gpu: float | None = None  # None when it can't be read
    nvidia: Nvidia | None = None
    game: Program | None = None
    game_in_front: bool = False
    # The game runs on the slower graphics chip while the NVIDIA card has nothing to do.
    wrong_card: bool = False
    others: list[Program] = field(default_factory=list)


if sys.platform == "win32":
    from ctypes import wintypes

    class _Value(ctypes.Structure):
        _fields_ = [("status", wintypes.DWORD), ("number", ctypes.c_double)]

    class _Item(ctypes.Structure):
        _fields_ = [("name", wintypes.LPWSTR), ("value", _Value)]

    _pdh = ctypes.WinDLL("pdh")
    _DWORDS = ctypes.POINTER(wintypes.DWORD)
    _HANDLES = ctypes.POINTER(wintypes.HANDLE)
    _pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, _HANDLES]
    _pdh.PdhAddEnglishCounterW.argtypes = [
        wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_size_t, _HANDLES,
    ]
    _pdh.PdhCollectQueryData.argtypes = [wintypes.HANDLE]
    _pdh.PdhGetFormattedCounterArrayW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, _DWORDS, _DWORDS, ctypes.c_void_p,
    ]
    _pdh.PdhCloseQuery.argtypes = [wintypes.HANDLE]
    for _function in ("PdhOpenQueryW", "PdhAddEnglishCounterW", "PdhCollectQueryData",
                      "PdhGetFormattedCounterArrayW", "PdhCloseQuery"):
        getattr(_pdh, _function).restype = wintypes.DWORD
_MORE_DATA = 0x800007D2
_AS_NUMBER = 0x00000200 | 0x00008000  # a double that may be above 100


class Counters:
    """Windows performance counters. One that this computer doesn't have reads as empty."""

    def __init__(self, paths: list[str]) -> None:
        self._counters: dict[str, object] = {}
        self._query = None
        if sys.platform != "win32":
            return
        query = wintypes.HANDLE()
        if _pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)):
            return
        self._query = query
        for path in paths:
            counter = wintypes.HANDLE()
            if not _pdh.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(counter)):
                self._counters[path] = counter
        self.collect()

    def collect(self) -> None:
        if self._query:
            _pdh.PdhCollectQueryData(self._query)

    def read(self, path: str) -> list[tuple[str, float]]:
        """The name and value of every instance. Names can repeat."""
        counter = self._counters.get(path)
        if counter is None:
            return []
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        ask = _pdh.PdhGetFormattedCounterArrayW
        sizes = ctypes.byref(size), ctypes.byref(count)
        if ask(counter, _AS_NUMBER, *sizes, None) != _MORE_DATA:
            return []
        # Windows puts the names behind the items, in the same buffer.
        buffer = ctypes.create_string_buffer(size.value)
        if ask(counter, _AS_NUMBER, *sizes, buffer):
            return []
        items = ctypes.cast(buffer, ctypes.POINTER(_Item))
        return [
            (items[i].name, items[i].value.number)
            for i in range(count.value) if items[i].value.status in (0, 1)
        ]

    def close(self) -> None:
        if self._query:
            _pdh.PdhCloseQuery(self._query)
        self._query = None
        self._counters.clear()


class _Utilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _Memory(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("total", "free", "used")]


_TOO_HOT = 0x20 | 0x40  # thermal slowdown, by the driver or by the card itself


def read_nvidia() -> Nvidia | None:
    """The first NVIDIA card, from the library that its driver installs."""
    if sys.platform != "win32":
        return None
    library = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "nvml.dll")
    try:
        nvml = ctypes.WinDLL(str(library))
        if nvml.nvmlInit_v2():
            return None
    except (OSError, AttributeError):
        return None
    try:
        card = ctypes.c_void_p()
        if nvml.nvmlDeviceGetHandleByIndex_v2(ctypes.c_uint(0), ctypes.byref(card)):
            return None
        use, memory = _Utilization(), _Memory()
        heat, reasons = ctypes.c_uint(), ctypes.c_ulonglong()
        if nvml.nvmlDeviceGetUtilizationRates(card, ctypes.byref(use)):
            return None
        if nvml.nvmlDeviceGetMemoryInfo(card, ctypes.byref(memory)):
            return None
        nvml.nvmlDeviceGetTemperature(card, ctypes.c_uint(0), ctypes.byref(heat))
        nvml.nvmlDeviceGetCurrentClocksEventReasons(card, ctypes.byref(reasons))
    except AttributeError:  # a driver too old to know one of these
        return None
    finally:
        nvml.nvmlShutdown()
    return Nvidia(
        use.gpu, memory.used, memory.total, heat.value, bool(reasons.value & _TOO_HOT)
    )


def graphics_use(engines: list[tuple[str, float]]) -> dict[str, dict[int, float]]:
    """For each graphics card, how busy each process keeps it. 0 stands for all of them.

    A card has several engines. Like Task Manager, this counts the busiest one.
    """
    totals: dict[tuple[str, int], dict[tuple[str, str], float]] = {}
    for name, percent in engines:
        if match := _ENGINE.match(name):
            pid, card, *engine = match.groups()
            for who in (int(pid), 0):
                used = totals.setdefault((card, who), {})
                used[tuple(engine)] = used.get(tuple(engine), 0) + percent
    cards: dict[str, dict[int, float]] = {}
    for (card, who), used in totals.items():
        cards.setdefault(card, {})[who] = min(100.0, max(used.values()))
    return cards


def graphics_memory(held: list[tuple[str, float]]) -> dict[str, dict[int, float]]:
    cards: dict[str, dict[int, float]] = {}
    for name, size in held:
        if match := _HELD.match(name):
            card = cards.setdefault(match[2], {})
            card[int(match[1])] = card.get(int(match[1]), 0) + size
    return cards


def private_memory(sizes: list[tuple[str, float]]) -> dict[int, float]:
    """By process number. The names look like "chrome:1234"."""
    found = {}
    for name, size in sizes:
        number = name.rpartition(":")[2]
        if number.isdecimal():
            found[int(number)] = size
    return found


def _kind(name: str, path: str, has_window: bool) -> str:
    if name in _AI_PROGRAMS:
        return AI
    windows = os.environ.get("SYSTEMROOT", r"C:\Windows").casefold() + "\\"
    if name in _WINDOWS_PARTS or path.casefold().startswith(windows):
        return WINDOWS
    # Without a path it is something protected, such as a driver's service.
    return APP if path or has_window else WINDOWS


def _game_title(titles: list[str], name: str) -> str:
    """The game's own window title, or its file name when the title says too much."""
    for title in titles:
        title = re.sub(r"\s*[(\[].*?[)\]]", "", title).strip()
        if 0 < len(title) <= 40:
            return title
    return name.removesuffix(".exe")


def find_game(programs: dict[str, Program], paths: dict[str, str], open_now: set[str]) -> str:
    """The program that is most likely the game, or ""."""
    best, best_score = "", 0.0
    for name, program in programs.items():
        if program.kind != APP or name in NOT_GAMES or name not in open_now:
            continue
        installed_as_game = bool(GAME_FOLDERS.search(paths.get(name, "")))
        if installed_as_game or program.gpu >= 15:
            score = 1000 * installed_as_game + program.gpu + 1
            if score > best_score:
                best, best_score = name, score
    return best


class PerformanceMeter:
    def __init__(self, desktop: WindowsDesktop | None = None) -> None:
        self._desktop = desktop or WindowsDesktop()

    def read(self) -> Reading:
        """Measure for two seconds. Blocks for that long."""
        counters = Counters([ENGINES, GRAPHICS_MEMORY, PRIVATE_MEMORY])
        try:
            card_before = read_nvidia()
            before = self._processor_time()
            started = time.monotonic()
            cores = psutil.cpu_percent(interval=SECONDS, percpu=True)
            after = self._processor_time()
            seconds = time.monotonic() - started
            counters.collect()
            use = graphics_use(counters.read(ENGINES))
            held = graphics_memory(counters.read(GRAPHICS_MEMORY))
            private = private_memory(counters.read(PRIVATE_MEMORY))
        finally:
            counters.close()
        nvidia = read_nvidia()

        titles: dict[int, list[str]] = {}
        for window in self._desktop.windows():
            titles.setdefault(window.process, []).append(window.title)

        programs: dict[str, Program] = {}
        paths: dict[str, str] = {}
        windows: dict[str, list[str]] = {}
        members: dict[str, set[int]] = {}
        for pid, (process, spent) in after.items():
            try:
                name = process.name().casefold()
                # ARC.exe and Python's launcher both start a second process.
                own = pid in (os.getpid(), os.getppid()) and name.startswith(("arc", "python"))
                name = "a.r.c." if own else name
                program = programs.setdefault(name, Program(name))
                program.ram += private.get(pid) or process.memory_info().rss
                if not paths.get(name):
                    paths[name] = self._path(process)
            except psutil.Error:
                continue
            members.setdefault(name, set()).add(pid)
            windows.setdefault(name, []).extend(titles.get(pid, []))
            if pid in before:
                share = (spent - before[pid][1]) / seconds / len(cores)
                program.cpu += max(0.0, 100 * share)
        for name, program in programs.items():
            program.kind = SELF if name == "a.r.c." else _kind(
                name, paths[name], bool(windows[name])
            )
            program.label = _WINDOWS_PARTS.get(name, "")

        def on(card: str) -> None:
            for name, program in programs.items():
                pids = members[name]
                program.gpu = min(100.0, sum(use.get(card, {}).get(p, 0) for p in pids))
                program.vram = sum(held.get(card, {}).get(p, 0) for p in pids)

        # A laptop has two graphics cards. What counts is the one that the game is on.
        open_now = {name for name, found in windows.items() if found}
        best = ("", "")
        for card in sorted(use, key=lambda c: use[c].get(0, 0)):
            on(card)
            game = find_game(programs, paths, open_now)
            if game and (not best[1] or programs[game].gpu >= 1):
                best = (card, game)
            elif not best[1]:
                best = (card, "")
        if not use:
            best = ("", find_game(programs, paths, open_now))
        card, name = best
        on(card)
        game = programs.pop(name, None) if name else None
        if game:
            game.label = _game_title(windows[name], name)

        percent = use[card].get(0, 0) if card else nvidia.percent if nvidia else None
        busy = max(n.percent for n in (card_before, nvidia) if n) if nvidia else 0
        if nvidia and card_before and nvidia.too_hot and not card_before.too_hot:
            nvidia = Nvidia(**{**vars(nvidia), "too_hot": False})  # only for a moment
        memory, battery = psutil.virtual_memory(), self._battery()
        return Reading(
            cpu=sum(cores) / len(cores), busiest_core=max(cores),
            ram_used=memory.total - memory.available, ram_total=memory.total,
            on_battery=bool(battery and battery.power_plugged is False),
            gpu=percent, nvidia=nvidia, game=game,
            game_in_front=bool(game and self._desktop.process_in_front() in members[name]),
            wrong_card=bool(game and nvidia and game.gpu >= 40 and busy <= 10),
            others=list(programs.values()),
        )

    @staticmethod
    def _processor_time() -> dict[int, tuple[psutil.Process, float]]:
        found = {}
        for process in psutil.process_iter():
            try:
                if process.pid:  # 0 stands for the processor doing nothing
                    times = process.cpu_times()
                    found[process.pid] = (process, times.user + times.system)
            except psutil.Error:
                continue
        return found

    @staticmethod
    def _path(process: psutil.Process) -> str:
        try:
            return process.exe() or ""
        except (psutil.Error, OSError):
            return ""

    @staticmethod
    def _battery():
        try:
            return psutil.sensors_battery()
        except (AttributeError, OSError, RuntimeError):
            return None
