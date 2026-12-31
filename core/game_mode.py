"""Game mode: "Arc, game time" and "Arc, game over".

These phrases are recognised here and not by the AI, because the AI is one of the
things that game mode removes from memory.
"""

from __future__ import annotations

import asyncio
import random
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from computer.apps import AppLauncher
from computer.games import Game, GameLibrary
from computer.windows_api import Window, WindowsDesktop
from config.settings import Settings
from core.ollama_client import OllamaError
from core.tools import Confirm, Notify, Tool, ToolBox, ToolError, ToolEvent

CLOSE_SECONDS = 8.0
EXIT_SECONDS = 3.0

_CALL = r"(?:(?:hey |ok(?:ay)? )?a\.?r\.?c\b[\s,.:!]*)?"
_START = re.compile(
    _CALL + r"(?:it['’]?s |start |turn on |activate |enter )?(?:game|gaming)\s?(?:time|mode)(?: on)?"
    r"(?:(?:\s*[,:]|\s+with|\s+for)\s*(?P<game>[^\s.!?].*?))?[\s.!]*",
    re.IGNORECASE,
)
_END = re.compile(
    _CALL + r"(?:game\s?over|(?:game|gaming)\s?(?:time|mode)(?:['’]s| is)? (?:over|off|done)"
    r"|(?:end|stop|exit|leave|turn off|quit) (?:game|gaming)\s?(?:time|mode))[\s.!]*",
    re.IGNORECASE,
)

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
_READY = (
    "Do try to make it look intentional.",
    "I'll be here, quietly not judging.",
    "Should it go badly, we'll blame the lag.",
    "Homework has been informed of your absence.",
)


@dataclass(frozen=True)
class Phrase:
    start: bool
    game: str = ""  # a game named in the phrase, as in "game time with Minecraft"


def find_phrase(text: str) -> Phrase | None:
    """The game mode command, if that is all that was said."""
    text = text.strip()
    if _END.fullmatch(text):
        return Phrase(start=False)
    if match := _START.fullmatch(text):
        return Phrase(start=True, game=match["game"] or "")
    return None


def app_label(program: str) -> str:
    stem = program.removesuffix(".exe")
    return _NAMES.get(program, stem[:1].upper() + stem[1:])


def _join(names: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


class GameMode:
    def __init__(
        self, library: GameLibrary | None = None, desktop: WindowsDesktop | None = None
    ) -> None:
        self._library = library or GameLibrary(AppLauncher())
        self._desktop = desktop or WindowsDesktop()
        self.active = False
        self.game_opened = False  # whether the latest "game time" got the game going

    def choices(self) -> tuple[list[str], list[str], list[str]]:
        """For the settings: games, other apps, and programs that are open now."""
        return (*self._library.choices(), sorted(self._open_programs()))

    def end(self) -> str:
        if not self.active:
            return "Game mode wasn't on, but I admire the closure."
        self.active = self.game_opened = False
        return "Game mode is off. The AI loads again with your next question."

    async def start(
        self, phrase: Phrase, settings: Settings, unload: Callable[[], Awaitable[int | None]],
        toolbox: ToolBox, confirm: Confirm, notify: Notify,
    ) -> str:
        """Close the chosen apps, unload the AI, then open the game."""
        self.game_opened = False
        said, went_well = [], True

        async def step(tool: Tool, tell: Notify = notify) -> bool:
            nonlocal went_well
            result = await toolbox.execute(tool, {}, confirm, tell)
            if result.startswith("NOT DONE"):
                said.append("I left your apps open.")
                return False
            failed = result.startswith("FAILED")
            went_well = went_well and not failed
            said.append(result.removeprefix("FAILED. "))
            return not failed

        def quiet(_: ToolEvent) -> None:
            """Only looking. What it leads to is what belongs in the history."""

        # The game is looked up first, so that a misheard name doesn't close anything.
        wanted, game = phrase.game or settings.game, None
        if wanted:
            found: list[Game] = []

            def find() -> str:
                found.append(self._library.find(wanted))
                return f"Found {found[0].name}."

            if not await step(Tool("find_game", "", find, lambda: f"Find {wanted}"), quiet):
                return f"{said[0]} So I haven't changed anything."
            said.clear()
            game = found[0]

        self.active = True
        if settings.game_close:
            targets: dict[str, list[Window]] = {}

            def look() -> str:
                targets.update(self._open_programs(settings.game_close))
                return _join([app_label(p) for p in targets]) if targets else "None are open."

            looked = await step(Tool("find_apps", "", look, lambda: "Look for apps"), quiet)
            if looked:
                said.pop()
            if targets:
                names = _join([app_label(p) for p in targets])
                await step(Tool(
                    "close_apps", "", lambda: self._close(targets), lambda: f"Close {names}",
                    risk=lambda: "Work that isn't saved in them can be lost. If you cancel, "
                    "they stay open and the game still starts.",
                ))

        loop = asyncio.get_running_loop()

        def unload_ai() -> str:
            # Actions run on their own thread, but Ollama is reached from this one.
            try:
                size = asyncio.run_coroutine_threadsafe(unload(), loop).result()
            except OllamaError as exc:
                raise ToolError(str(exc)) from exc
            if size is None:
                return "The AI wasn't loaded, so there was nothing to unload."
            return f"The AI is unloaded, which frees about {size / 1024**3:.1f} GB."

        await step(Tool("unload_ai", "", unload_ai, lambda: "Unload the AI"))
        if game:
            self.game_opened = await step(Tool(
                "open_game", "", lambda: self._library.open(game), lambda: f"Start {game.name}"
            ))
        else:
            said.append("Pick a game in Settings and I'll start that for you too.")
        if self.game_opened and went_well:
            said.append(random.choice(_READY))
        return " ".join(said)

    def _open_programs(self, wanted: list[str] | None = None) -> dict[str, list[Window]]:
        """Open windows for each program that game mode may close."""
        found: dict[str, list[Window]] = {}
        for window in self._desktop.windows():
            program = self._desktop.program(window)
            if program and program not in _KEEP and (wanted is None or program in wanted):
                found.setdefault(program, []).append(window)
        return found

    def _close(self, targets: dict[str, list[Window]]) -> str:
        """Close these windows as their X buttons do, and say what really happened."""
        asked = {window.handle for windows in targets.values() for window in windows}

        def still_open() -> dict[str, list[Window]]:
            # Looked up again, because Windows may reuse a handle for another program.
            now = self._open_programs(list(targets))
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
            said.append(f"Closed {_join(closed)}.")
        if hidden:
            names = [app_label(p) for p in gone if p in hidden]
            verb = "is" if len(names) == 1 else "are"
            said.append(f"{_join(names)} {verb} still running in the background.")
        if left:
            names = [app_label(p) for p in left]
            verb = "is" if len(names) == 1 else "are"
            said.append(f"{_join(names)} {verb} still open, perhaps to ask about unsaved work.")
        return " ".join(said)


def _wait(check, seconds: float):
    """Repeat `check` until it returns nothing or time is up. Returns the last answer."""
    deadline = time.monotonic() + seconds
    while (left := check()) and time.monotonic() < deadline:
        time.sleep(0.1)
    return left
