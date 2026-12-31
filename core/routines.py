"""Routines: shortcuts that the user names, such as "Arc, homework mode".

Like game mode, they are recognised here and not by the AI, so a routine always does
exactly what was chosen for it in Settings.
"""

from __future__ import annotations

import difflib
import re

from computer.clip_library import is_gallery_request
from computer.clips import is_clip_request
from computer.games import GameLibrary
from computer.music import MusicPlayer
from computer.web import clean_url, open_website
from config.settings import Routine
from core import tone
from core.app_closer import AppCloser, join
from core.briefing import is_briefing_request
from core.game_mode import CALL, find_phrase
from core.gaming_stats import find_stats_request
from core.memories import as_reminder, find_memory_request
from core.performance import is_lag_question
from core.reminders import find_request
from core.screen import find_look
from core.tools import Confirm, Notify, Tool, ToolBox, ToolError
from voice.dictation import find_dictation

_CALL = re.compile(CALL, re.IGNORECASE)
_LEAD = re.compile(
    r"(?:please )?(?:(?:start|run|begin|activate|enter|turn on|switch to|go into|do|it s|it is"
    r"|its|time for|let s do)\s)?(?:the |my )?"
)
_OPEN = re.compile(r"(?:please )?(?:open|launch)\s(?:the |my )?(?=.* (?:mode|routine)$)")
_KIND = re.compile(r" (?:mode|routine)$")
_LIST = re.compile(
    r"(?:(?:what|which) (?:are my routines|routines (?:do i have|are there|can you (?:do|run)))"
    r"|(?:list|show|tell)(?: me)? (?:all )?(?:of )?my routines)(?: please)?"
)
_READY: tone.Lines = (
    (
        "Everything is ready for you.",
        "All is in order. Do let me know if you need anything else.",
        "It was my pleasure.",
    ),
    (
        "The rest, regrettably, is up to you.",
        "Everything is in its place. I shall try not to look smug.",
        "The stage is set. Do make an entrance.",
        "All that for a few words. You're welcome.",
    ),
    (
        "I've done the hard part. You merely have to do all of it.",
        "Please, don't get up. Clearly you weren't going to.",
        "All set. Now comes the part where you pretend to be busy.",
        "Several clicks saved. Spend them wisely.",
    ),
    (
        "Everything is ready except you, as usual.",
        "I give it ten minutes before you're watching videos.",
        "I did all the work. Do take the credit, it's what you're good at.",
        "You've now run out of excuses. I counted.",
    ),
)


def _plain(text: str) -> str:
    """Lower case words without punctuation."""
    text = text.replace("&", " and ").casefold()
    return " ".join(re.findall(r"\w+", text))


def _key(name: str) -> str:
    """What tells two routines apart: "Homework" and "home work mode" are the same."""
    return _KIND.sub("", _plain(name)).replace(" ", "")


def find_routine(text: str, routines: list[Routine]) -> Routine | None:
    """The routine that was asked for, if that is all that was said."""
    said = _plain(_CALL.sub("", text.strip(), count=1))
    said = re.sub(r" please$", "", said)
    # As it was said first, so that a routine may be called "Do my homework".
    forms = [said, _LEAD.sub("", said, count=1), _OPEN.sub("", said, count=1)]
    for form in forms:
        for routine in routines:
            if form.replace(" ", "") == _plain(routine.name).replace(" ", ""):
                return routine
            if _KIND.search(form) and _key(form) == _key(routine.name):
                return routine
    # Speech recognition may be a letter off, as in "homeworks mode". Extra words
    # change the meaning, as in "end homework mode", so those never count.
    form = forms[1]
    if not _KIND.search(form):
        return None
    close = [
        routine for routine in routines
        if len(form.split()) <= len((_KIND.sub("", _plain(routine.name)) + " mode").split())
        and difflib.SequenceMatcher(None, _key(form), _key(routine.name)).ratio() >= 0.8
    ]
    return close[0] if len(close) == 1 else None


def is_list_request(text: str) -> bool:
    return _LIST.fullmatch(_plain(_CALL.sub("", text.strip(), count=1))) is not None


def list_routines(routines: list[Routine]) -> str:
    if not routines:
        return "You don't have any routines yet. You can make one in Settings, under Routines."
    return f"You have {join([routine.name for routine in routines])}. Say the name to start one."


def name_problem(name: str, others: list[Routine]) -> str:
    """Why a routine can't have this name, or ""."""
    if not _key(name):
        return "Give the routine a name."
    if any(_key(name) == _key(other.name) for other in others):
        return "You already have a routine with that name."
    if (find_phrase(name) or is_clip_request(name) or is_lag_question(name)
            or find_request(name) or is_list_request(name) or is_briefing_request(name)
            or find_stats_request(name) or is_gallery_request(name)
            or find_look(name) is not None or find_memory_request(name) or as_reminder(name)
            or find_dictation(name) or _key(name) in ("stop", "cancel", "quiet", "arc", "snooze")):
        return "A.R.C. already uses that phrase for something else. Pick another name."
    return ""


class Routines:
    def __init__(self, library: GameLibrary, closer: AppCloser, music: MusicPlayer) -> None:
        self._library, self._closer, self._music = library, closer, music

    async def run(
        self, routine: Routine, toolbox: ToolBox, confirm: Confirm, notify: Notify
    ) -> str:
        """Close, open and play what was chosen. One failure doesn't stop the rest."""
        said, opened, problems = [], [], []

        if routine.close:
            result = await self._closer.close(
                routine.close, "the rest of the routine still runs", toolbox, confirm, notify
            )
            if result.startswith("NOT DONE"):
                problems.append("I left your apps open.")
            elif result.startswith("FAILED"):
                problems.append(result.removeprefix("FAILED. "))
            elif result:
                said.append(result)

        async def step(tool: Tool) -> str:
            result = await toolbox.execute(tool, {}, confirm, notify)
            if result.startswith("FAILED"):
                problems.append(result.removeprefix("FAILED. "))
                return ""
            return result

        for name in routine.apps:
            if await step(Tool(
                "open_app", "", lambda name=name: self._library.open(self._library.find(name)),
                lambda name=name: f"Open {name}",
            )):
                opened.append(name)
        for site in routine.sites:
            if await step(Tool(
                "open_website", "", lambda site=site: open_website(site),
                lambda site=site: f"Open {site}",
            )):
                opened.append(site_label(site))
        if opened:
            said.append(f"Opening {join(opened)}.")
        if routine.music:
            said.append(await step(Tool(
                "play_music", "", lambda: self._music.start(routine.music),
                lambda: f"Play music from {routine.music}",
            )))
        said += problems
        if not problems:
            said.append(tone.pick(_READY))
        return " ".join(filter(None, said))


def site_label(site: str) -> str:
    """The short form of an address, for reading aloud."""
    try:
        return clean_url(site).split("://", 1)[1].split("/")[0].removeprefix("www.")
    except ToolError:
        return site
