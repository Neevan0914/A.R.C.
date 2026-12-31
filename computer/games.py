"""Finding and starting installed games.

Steam and Epic games are often missing from the Start menu, so they are read from
the launchers' own lists. As with apps, only a game on these lists can be started.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from computer.apps import App, AppLauncher, find_best
from core.tools import ToolError

_PAIR = re.compile(r'"(\w+)"\s+"((?:[^"\\]|\\.)*)"')
_NOT_GAMES = re.compile(r"^(?:steamworks common|proton\b|steam linux runtime|steamvr$)", re.I)
_STEAM_INSTALLED = 4  # a bit in StateFlags


@dataclass(frozen=True)
class Game:
    name: str
    url: str = ""  # for Steam and Epic
    app: App | None = None  # for everything in the Start menu


def _read(path: Path) -> str:
    try:
        return path.read_text("utf-8", errors="replace")
    except OSError:
        return ""


def steam_folder() -> Path | None:
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return None


def epic_folder() -> Path | None:
    base = os.environ.get("PROGRAMDATA")
    return Path(base, "Epic/EpicGamesLauncher/Data/Manifests") if base else None


def steam_games(steam: Path | None) -> list[Game]:
    if steam is None:
        return []
    folders = {steam}
    for key, value in _PAIR.findall(_read(steam / "steamapps/libraryfolders.vdf")):
        if key == "path":
            folders.add(Path(value.replace("\\\\", "\\")))
    games = {}
    for folder in folders:
        for manifest in (folder / "steamapps").glob("appmanifest_*.acf"):
            # The first of each name counts: later sections repeat some of them.
            data: dict[str, str] = {}
            for key, value in _PAIR.findall(_read(manifest)):
                data.setdefault(key, value)
            number, name = data.get("appid", ""), data.get("name", "").replace('\\"', '"')
            flags = data.get("StateFlags", "")
            installed = flags.isdecimal() and int(flags) & _STEAM_INSTALLED
            if re.fullmatch(r"[0-9]+", number) and name and installed:
                if not _NOT_GAMES.search(name):
                    games[number] = Game(name, f"steam://rungameid/{number}")
    return list(games.values())


def epic_games(manifests: Path | None) -> list[Game]:
    games = []
    for path in manifests.glob("*.item") if manifests else ():
        try:
            data = json.loads(_read(path))
            name, app = data["DisplayName"], data["AppName"]
            is_game = "games" in data.get("AppCategories", ["games"])
            complete = not data.get("bIsIncompleteInstall")
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if is_game and complete and name and re.fullmatch(r"[A-Za-z0-9._-]+", str(app)):
            url = f"com.epicgames.launcher://apps/{app}?action=launch&silent=true"
            games.append(Game(str(name), url))
    return games


def store_games() -> list[Game]:
    return steam_games(steam_folder()) + epic_games(epic_folder())


class GameLibrary:
    def __init__(
        self, apps: AppLauncher,
        list_games: Callable[[], list[Game]] = store_games,
        open_url: Callable[[str], None] | None = None,
    ) -> None:
        self._apps, self._list_games = apps, list_games
        self._open_url = open_url or (lambda url: os.startfile(url))

    def choices(self) -> tuple[list[str], list[str]]:
        """Names to choose from: Steam and Epic games, then the Start menu."""
        games = {game.name for game in self._list_games()}
        try:
            others = {app.name for app in self._start_menu()} - games
        except ToolError:
            others = set()
        return sorted(games, key=str.casefold), sorted(others, key=str.casefold)

    def find(self, query: str) -> Game:
        found = {game.name: game for game in self._list_games()}
        try:
            for app in self._start_menu():
                found.setdefault(app.name, Game(app.name, app=app))
        except ToolError:
            if not found:
                raise
        return found[find_best(query, list(found))]

    def open(self, game: Game) -> str:
        if game.app:
            self._apps.start(game.app)
        else:
            try:
                self._open_url(game.url)
            except OSError as exc:
                raise ToolError(f"Windows could not start {game.name}.") from exc
        return f"Asked Windows to start {game.name}."

    def _start_menu(self) -> list[App]:
        # Nobody's game is PowerShell. Those stay behind their own confirmations.
        return [app for app in self._apps.all() if not app.sensitive]
