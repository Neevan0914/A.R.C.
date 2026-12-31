"""Closes the apps that the user picked, for game mode and routines."""

from __future__ import annotations

import time

from computer.windows_api import Window, WindowsDesktop
from core.tools import Confirm, Notify, Tool, ToolBox, ToolError, ToolEvent

CLOSE_SECONDS = 8.0
EXIT_SECONDS = 3.0

# Windows itself, and what A.R.C. needs. These are never closed, whatever is asked.
_KEEP = {
    "explorer.exe", "applicationframehost.exe", "systemsettings.exe", "textinputhost.exe",
    "shellexperiencehost.exe", "startmenuexperiencehost.exe", "searchhost.exe",
    "lockapp.exe", "taskmgr.exe", "arc.exe", "ollama.exe", "ollama app.exe",
}
_NAMES = {
    "msedge.exe": "Microsoft Edge", "winword.exe": "Word", "powerpnt.exe": "PowerPoint",
    "code.exe": "Visual Studio Code", "ms-teams.exe": "Microsoft Teams",
    "steamwebhelper.exe": "Steam", "olk.exe": "Outlook", "obs64.exe": "OBS Studio",
    "vlc.exe": "VLC",
}


def app_label(program: str) -> str:
    stem = program.removesuffix(".exe")
    return _NAMES.get(program, stem[:1].upper() + stem[1:])


def join(names: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


class AppCloser:
    def __init__(self, desktop: WindowsDesktop) -> None:
        self._desktop = desktop

    async def close(
        self, programs: list[str], otherwise: str,
        toolbox: ToolBox, confirm: Confirm, notify: Notify,
    ) -> str:
        """Close those that are open, once confirmed. Returns the result, or "" if none are.

        `otherwise` says what still happens when the user cancels.
        """
        targets: dict[str, list[Window]] = {}

        def look() -> str:
            targets.update(self.open_programs(programs))
            return "Looked."

        def quiet(_: ToolEvent) -> None:
            """Only looking. What it leads to is what belongs in the history."""

        result = await toolbox.execute(
            Tool("find_apps", "", look, lambda: "Look for apps"), {}, confirm, quiet
        )
        if not targets:
            return result if result.startswith("FAILED") else ""
        names = join([app_label(p) for p in targets])
        return await toolbox.execute(Tool(
            "close_apps", "", lambda: self._close_windows(targets), lambda: f"Close {names}",
            risk=lambda: "Work that isn't saved in them can be lost. If you cancel, "
            f"they stay open and {otherwise}.",
        ), {}, confirm, notify)

    def open_programs(self, wanted: list[str] | None = None) -> dict[str, list[Window]]:
        """Open windows for each program that may be closed."""
        found: dict[str, list[Window]] = {}
        for window in self._desktop.windows():
            program = self._desktop.program(window)
            if program and program not in _KEEP and (wanted is None or program in wanted):
                found.setdefault(program, []).append(window)
        return found

    def _close_windows(self, targets: dict[str, list[Window]]) -> str:
        """Close these windows as their X buttons do, and say what really happened."""
        asked = {window.handle for windows in targets.values() for window in windows}

        def still_open() -> dict[str, list[Window]]:
            # Looked up again, because Windows may reuse a handle for another program.
            now = self.open_programs(list(targets))
            left = {p: [w for w in ws if w.handle in asked] for p, ws in now.items()}
            return {p: ws for p, ws in left.items() if ws}

        for windows in still_open().values():
            for window in windows:
                try:
                    self._desktop.close(window)
                except ToolError:
                    pass  # It just closed, or isn't allowed. Which one shows below.
        left = _wait(still_open, CLOSE_SECONDS)
        gone = [p for p in targets if p not in left]
        hidden = _wait(lambda: self._desktop.running(gone), EXIT_SECONDS) if gone else set()
        closed = [app_label(p) for p in gone if p not in hidden]
        said = []
        if closed:
            said.append(f"Closed {join(closed)}.")
        if hidden:
            names = [app_label(p) for p in gone if p in hidden]
            verb = "is" if len(names) == 1 else "are"
            said.append(f"{join(names)} {verb} still running in the background.")
        if left:
            names = [app_label(p) for p in left]
            verb = "is" if len(names) == 1 else "are"
            said.append(f"{join(names)} {verb} still open, perhaps to ask about unsaved work.")
        return " ".join(said)


def _wait(check, seconds: float):
    """Repeat `check` until it returns nothing or time is up. Returns the last answer."""
    deadline = time.monotonic() + seconds
    while (left := check()) and time.monotonic() < deadline:
        time.sleep(0.1)
    return left
