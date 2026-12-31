"""Game mode: "Arc, game time" and "Arc, game over".

These phrases are recognised here and not by the AI, because the AI is one of the
things that game mode removes from memory.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from computer.apps import AppLauncher
from computer.games import Game, GameLibrary
from computer.windows_api import WindowsDesktop
from config.settings import Settings
from core import tone
from core.app_closer import AppCloser
from core.ollama_client import OllamaError
from core.tools import Confirm, Notify, Tool, ToolBox, ToolError, ToolEvent

CALL = r"(?:(?:hey |ok(?:ay)? )?a\.?r\.?c\b[\s,.:!]*)?"
_START = re.compile(
    CALL + r"(?:it['’]?s |start |turn on |activate |enter )?(?:game|gaming)\s?(?:time|mode)(?: on)?"
    r"(?:(?:\s*[,:]|\s+with|\s+for)\s*(?P<game>[^\s.!?].*?))?[\s.!]*",
    re.IGNORECASE,
)
_END = re.compile(
    CALL + r"(?:game\s?over|(?:game|gaming)\s?(?:time|mode)(?:['’]s| is)? (?:over|off|done)"
    r"|(?:end|stop|exit|leave|turn off|quit) (?:game|gaming)\s?(?:time|mode))[\s.!]*",
    re.IGNORECASE,
)

_READY: tone.Lines = (
    ("Enjoy your game.", "Have a wonderful time.", "I wish you the best of luck."),
    (
        "Do try to make it look intentional.",
        "I'll be here, quietly not judging.",
        "Should it go badly, we'll blame the lag.",
        "Homework has been informed of your absence.",
    ),
    (
        "I'll be here, judging at a comfortable volume.",
        "Do try to win one. For the novelty.",
        "I've prepared several excuses, should you need them.",
        "Your responsibilities send their regards.",
    ),
    (
        "The other team thanks you in advance.",
        "The computer is ready. That makes one of you.",
        "I'd say good luck, but let's be realistic.",
        "Try to last longer than the loading screen.",
    ),
)
_NOT_ON: tone.Lines = (
    (", so all is as it should be.",),
    (", but I admire the closure.",),
    (". You've ended nothing, and with such confidence.",),
    (". Quitting before you start, a new personal best.",),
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


class GameMode:
    def __init__(
        self, library: GameLibrary | None = None, desktop: WindowsDesktop | None = None
    ) -> None:
        # What was played since a moment, for the end. Set by the window.
        self.summary: Callable[[float], str] = lambda since: ""
        self._started = 0.0
        self.library = library or GameLibrary(AppLauncher())
        self.desktop = desktop or WindowsDesktop()
        self.closer = AppCloser(self.desktop)
        self.active = False
        self.game_opened = False  # whether the latest "game time" got the game going

    def choices(self) -> tuple[list[str], list[str], list[str]]:
        """For the settings: games, other apps, and programs that are open now."""
        return (*self.library.choices(), sorted(self.closer.open_programs()))

    def end(self) -> str:
        if not self.active:
            return f"Game mode wasn't on{tone.pick(_NOT_ON)}"
        self.active = self.game_opened = False
        said = "Game mode is off. The AI loads again with your next question."
        return f"{said} {self.summary(self._started)}".rstrip()

    async def start(
        self, phrase: Phrase, settings: Settings, unload: Callable[[], Awaitable[int | None]],
        toolbox: ToolBox, confirm: Confirm, notify: Notify,
    ) -> str:
        """Close the chosen apps, unload the AI, then open the game."""
        self.game_opened = False
        said, went_well = [], True

        def note(result: str) -> bool:
            nonlocal went_well
            if result.startswith("NOT DONE"):
                said.append("I left your apps open.")
                return False
            failed = result.startswith("FAILED")
            went_well = went_well and not failed
            said.append(result.removeprefix("FAILED. "))
            return not failed

        async def step(tool: Tool, tell: Notify = notify) -> bool:
            return note(await toolbox.execute(tool, {}, confirm, tell))

        def quiet(_: ToolEvent) -> None:
            """Only looking. What it leads to is what belongs in the history."""

        # The game is looked up first, so that a misheard name doesn't close anything.
        wanted, game = phrase.game or settings.game, None
        if wanted:
            found: list[Game] = []

            def find() -> str:
                found.append(self.library.find(wanted))
                return f"Found {found[0].name}."

            if not await step(Tool("find_game", "", find, lambda: f"Find {wanted}"), quiet):
                return f"{said[0]} So I haven't changed anything."
            said.clear()
            game = found[0]

        self.active, self._started = True, time.time()
        if settings.game_close:
            result = await self.closer.close(
                settings.game_close, "the game still starts", toolbox, confirm, notify
            )
            if result:
                note(result)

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
                "open_game", "", lambda: self.library.open(game), lambda: f"Start {game.name}"
            ))
        else:
            said.append("Pick a game in Settings and I'll start that for you too.")
        if self.game_opened and went_well:
            said.append(tone.pick(_READY))
        return " ".join(said)
