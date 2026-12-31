"""The full list of things A.R.C. may do on the computer."""

from __future__ import annotations

from computer.apps import AppLauncher, find_best
from computer.clip_library import ClipLibrary
from computer.clips import ClipSaver
from computer.files import FileFinder
from computer.performance import PerformanceMeter
from computer.system_info import SystemMonitor
from computer.web import clean_url, open_website, web_search
from computer.windows_api import MEDIA_KEYS, Window, WindowsDesktop
from core.performance import TOOL as PERFORMANCE_TOOL, explain
from core.tools import Tool

_WINDOW_ACTIONS = {
    "switch_to": "Switch to",
    "minimize": "Minimize",
    "maximize": "Maximize",
    "restore": "Restore",
    "snap_left": "Snap left",
    "snap_right": "Snap right",
    "close": "Close",
}
_MEDIA_RESULT = "Pressed the {} media key. Whether anything is playing is not known."


def _text(description: str, choices: list[str] | None = None) -> dict:
    rule = {"type": "string", "description": description}
    return {**rule, "enum": choices} if choices else rule


class WindowTools:
    def __init__(self, desktop: WindowsDesktop) -> None:
        self._desktop = desktop

    def _find(self, title: str) -> Window:
        windows = self._desktop.windows()
        name = find_best(title, list({w.title for w in windows}))
        return next(w for w in windows if w.title == name)

    def list(self) -> str:
        titles = [w.title for w in self._desktop.windows()]
        if not titles:
            return "No other windows are open."
        plural = "window is" if len(titles) == 1 else "windows are"
        return "\n".join([f"{len(titles)} {plural} open.", *(f"- {t}" for t in titles)])

    def title(self, title: str, action: str) -> str:
        return f"{_WINDOW_ACTIONS[action]}: {self._find(title).title}"

    def risk(self, title: str, action: str) -> str | None:
        if action == "close":
            return "Closing a window can lose work that isn't saved."
        return None

    def act(self, title: str, action: str) -> str:
        window = self._find(title)
        if action == "switch_to":
            self._desktop.focus(window)
        elif action == "close":
            self._desktop.close(window)
            return f"Asked {window.title} to close. It may first ask about unsaved work."
        elif action.startswith("snap_"):
            self._desktop.snap(window, action.removeprefix("snap_"))
        else:
            self._desktop.show(window, action)
        return f"Done: {_WINDOW_ACTIONS[action].lower()}, {window.title}."


def build_tools(
    apps: AppLauncher | None = None,
    files: FileFinder | None = None,
    desktop: WindowsDesktop | None = None,
    clips: ClipSaver | None = None,
    meter: PerformanceMeter | None = None,
    library: ClipLibrary | None = None,
) -> list[Tool]:
    apps = apps or AppLauncher()
    files = files or FileFinder()
    desktop = desktop or WindowsDesktop()
    library = library or ClipLibrary()
    clips = clips or ClipSaver(desktop.press_save_replay, keep=library.add)
    meter = meter or PerformanceMeter(desktop)
    windows = WindowTools(desktop)
    monitor = SystemMonitor()

    def system_info() -> str:
        s = monitor.read(cpu_seconds=0.5)
        battery = "No battery detected."
        if s.battery_percent is not None:
            power = "plugged in" if s.plugged_in else "on battery"
            battery = f"Battery {s.battery_percent:.0f}%, {power}."
        return (
            f"CPU {s.cpu_percent:.0f}%. Memory {s.ram_percent:.0f}% "
            f"({s.ram_used_gb:.1f} of {s.ram_total_gb:.1f} GB). {battery}"
        )

    def media(action: str) -> str:
        volume = action in ("volume_up", "volume_down")
        # One press changes the volume by 2%, which is hard to notice.
        desktop.press_media_key(action, 5 if volume else 1)
        if volume:
            return f"Turned the volume {action.removeprefix('volume_')} by about 10%."
        return _MEDIA_RESULT.format(action.replace("_", "/"))

    return [
        Tool(
            "open_app",
            "Open an app installed on this computer. To bring back an app that is already "
            "open, use manage_window with switch_to.",
            apps.open,
            lambda name: f"Open {apps.find(name).name}",
            {"name": _text("The app's name, for example Spotify")},
            apps.risk,
        ),
        Tool(
            "open_website",
            "Open a website in the user's browser.",
            open_website,
            lambda url: f"Open {clean_url(url)}",
            {"url": _text("The address, for example https://github.com")},
        ),
        Tool(
            "web_search",
            "Show web search results in the user's browser. You cannot read the results.",
            web_search,
            lambda query: f"Search the web for “{query}”",
            {"query": _text("What to search for")},
        ),
        Tool(
            "search_files",
            "Find files by name in the user's Desktop, Documents, Downloads, Pictures, "
            "Music and Videos folders. Returns a numbered list.",
            files.search,
            lambda query: f"Find files matching “{query}”",
            {"query": _text("Words in the file name, or an extension such as .pdf")},
        ),
        Tool(
            "open_file",
            "Open a file from the latest search_files list, or show it in its folder.",
            files.open,
            files.title,
            {
                "number": {"type": "integer", "description": "The file's number in the list"},
                "action": _text("What to do", ["open", "show_in_folder"]),
            },
            files.risk,
        ),
        Tool(
            "list_windows",
            "List the windows that are open now.",
            windows.list,
            lambda: "List open windows",
        ),
        Tool(
            "manage_window",
            "Switch to, minimize, maximize, restore, snap or close an open window.",
            windows.act,
            windows.title,
            {
                "title": _text("The window's title or app name, for example Notepad"),
                "action": _text("What to do", list(_WINDOW_ACTIONS)),
            },
            windows.risk,
        ),
        Tool(
            "control_media",
            "Control music or video playback, and the system volume.",
            media,
            lambda action: f"Media: {action.replace('_', ' ')}",
            {"action": _text("What to do", list(MEDIA_KEYS))},
        ),
        Tool(
            "get_system_info",
            "Get the current CPU, memory and battery status.",
            system_info,
            lambda: "Check system status",
        ),
        Tool(
            PERFORMANCE_TOOL,
            "Find out why a game or the computer is slow or lagging, and which programs "
            "use the processor, memory and graphics card.",
            lambda: explain(meter.read()),
            lambda: "Check what slows things down",
        ),
        Tool(
            "save_clip",
            "Save the last seconds of the game with NVIDIA Instant Replay.",
            clips.save,
            lambda: "Save a game clip",
            for_ai=False,
        ),
    ]
