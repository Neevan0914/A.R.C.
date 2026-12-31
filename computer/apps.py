"""Finding and starting installed apps.

Only apps that Windows lists in the Start menu can be started. The AI's text is
used to search that list and is never run as a command.
"""

from __future__ import annotations

import difflib
import json
import re
import subprocess
import time
from dataclasses import dataclass

from core.tools import ToolError

_LIST_COMMAND = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
    "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"
)
_ALIASES = {
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "edge": "microsoft edge",
    "browser": "microsoft edge",
    "explorer": "file explorer",
    "files": "file explorer",
    "calc": "calculator",
}
# These can change or damage the system, so starting them needs confirmation.
_SENSITIVE = re.compile(
    r"uninstall|powershell|command prompt|terminal|\bcmd\b|\bbash\b|\bwsl\b|registry|regedit"
    r"|\bservices\b|computer management|disk clean|defragment|recovery|system configuration"
    r"|task scheduler|policy|firewall|\brun\b|administrative|windows tools|odbc|iscsi",
    re.IGNORECASE,
)


class NotFound(ToolError):
    """Nothing has that name."""


@dataclass(frozen=True)
class App:
    name: str
    app_id: str

    @property
    def sensitive(self) -> bool:
        return bool(_SENSITIVE.search(self.name) or _SENSITIVE.search(self.app_id))


def list_start_apps() -> list[App]:
    try:
        output = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _LIST_COMMAND],
            capture_output=True, timeout=20, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
        data = json.loads(output.decode("utf-8-sig"))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ToolError("Windows did not return the list of installed apps.") from exc
    rows = data if isinstance(data, list) else [data]
    # Some Start menu entries are web links or documents rather than apps.
    return [
        App(row["Name"], row["AppID"])
        for row in rows
        if row.get("Name") and row.get("AppID") and "://" not in row["AppID"]
    ]


def start_app(app: App) -> None:
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app.app_id}"])


def find_best(query: str, names: list[str]) -> str:
    """The one name that clearly matches, or a ToolError listing the options."""
    wanted = query.casefold().strip()
    wanted = _ALIASES.get(wanted, wanted)
    folded = {name: name.casefold() for name in names}
    words = re.findall(r"\w+", wanted)
    levels = [
        [n for n, f in folded.items() if f == wanted],
        [n for n, f in folded.items() if words and set(words) <= set(re.findall(r"\w+", f))],
        [n for n, f in folded.items() if wanted in f],
        [
            n for n, f in folded.items()
            if difflib.SequenceMatcher(None, wanted, f).ratio() >= 0.8
        ],
    ]
    for matches in levels:
        # An uninstaller is only meant when it is asked for by name.
        if "uninstall" not in wanted:
            matches = [n for n in matches if "uninstall" not in n.casefold()]
        if len(matches) == 1:
            return matches[0]
        if matches:
            options = ", ".join(sorted(matches, key=len)[:6])
            raise ToolError(f"“{query}” could mean more than one thing: {options}.")
    raise NotFound(f"Nothing called “{query}” was found.")


class AppLauncher:
    CACHE_SECONDS = 300

    def __init__(self, list_apps=list_start_apps, start=start_app) -> None:
        self._list_apps, self._start = list_apps, start
        self._apps: list[App] = []
        self._loaded_at = float("-inf")

    def all(self) -> list[App]:
        if time.monotonic() - self._loaded_at > self.CACHE_SECONDS:
            self._apps = self._list_apps()
            self._loaded_at = time.monotonic()
        return self._apps

    def find(self, query: str) -> App:
        apps = self.all()
        name = find_best(query, list({app.name for app in apps}))
        return next(app for app in apps if app.name == name)

    def start(self, app: App) -> None:
        self._start(app)

    def risk(self, name: str) -> str | None:
        app = self.find(name)
        if app.sensitive:
            return f"{app.name} can make changes to your system."
        return None

    def open(self, name: str) -> str:
        app = self.find(name)
        self._start(app)
        return f"Asked Windows to open {app.name}."
