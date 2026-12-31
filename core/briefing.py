"""The daily briefing: "Arc, good morning".

Recognised here and not by the AI, so it is quick, and it works without the AI and, apart
from the weather, without the internet.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime

from computer.system_info import SystemMonitor
from computer.weather import Weather
from core import tone
from core.app_closer import join
from core.game_mode import CALL
from core.reminders import Reminders
from core.tools import Tool, ToolError
from core.when import clock

TOOL = "daily_briefing"
MAX_REMINDERS = 5  # more than this is too much to listen to
LOW_BATTERY = 20

_CALL = re.compile(CALL, re.IGNORECASE)
_ASKED = re.compile(
    r"(?:(?:a )?(?:very )?good )?morning(?: to you)?(?:,? (?:arc|a\.?r\.?c))?"
    r"|(?:please )?(?:brief me|(?:(?:give|read|tell) me |what(?:['’]s| is) (?!a )|start |do )?"
    r"(?:my |the |a )?(?:daily |morning )?briefing)(?: (?:for )?today)?(?:,? please)?",
    re.IGNORECASE,
)

# The first hour of each part of the day, and what A.R.C. thinks of being asked then.
# "Good morning" is said at any hour, so none of these depends on it.
_REMARKS: tuple[tuple[int, tone.Lines], ...] = (
    (0, (
        ("I do hope you are able to rest soon.", "If I may, some sleep would do you good."),
        ("Technically a morning, I'll grant you.",
         "Even the sun has the sense to be asleep."),
        ("Either very early or very late. Neither is a good look.",
         "Sleep is free, you know. You might try it."),
        ("At this hour that isn't a morning, it's a cry for help.",
         "Bats keep more respectable hours than you."),
    )),
    (5, (
        ("You are up early. I hope you slept well.", "A fine, early start, if I may say so."),
        ("Up before most of the birds. I'm quietly impressed.",
         "An early start. I shall try to keep up."),
        ("Awake at this hour, and on purpose? How ambitious.",
         "You're up early. Should I be worried?"),
        ("Up this early? Who are you, and what have you done with the usual one?",
         "An early start. Let's see if it's still impressive by noon."),
    )),
    (8, (
        ("I hope you slept well.", "I wish you a splendid day."),
        ("A perfectly civilized hour to begin.", "The day awaits, with modest expectations."),
        ("You've made it out of bed. The hard part of the day is over.",
         "A normal hour, for once. I'll make a note of it."),
        ("Upright and nearly awake. Let's not expect more than that.",
         "Another day, another chance to put everything off until tomorrow."),
    )),
    (11, (
        ("I hope you had a restful morning.", "There is plenty of the day left to enjoy."),
        ("The morning is almost over, but we needn't dwell on it.",
         "A relaxed start. I admire the confidence."),
        ("Just in time to catch the end of the morning.",
         "Breakfast has given up on you. Lunch is still hopeful."),
        ("The morning is nearly dead. You could at least have said goodbye.",
         "At this hour, people with goals are having lunch."),
    )),
    (12, (
        ("I hope your day is going well.", "I trust the day has been kind to you."),
        ("The morning has left without us, I'm afraid.",
         "The morning is behind us. I kept notes."),
        ("The morning waited for you as long as it could.",
         "You've skipped the morning entirely. Efficient."),
        ("The morning ended hours ago. Nobody thought to wake you, and now I see why.",
         "Half the day is gone, and here you are, asking what's in it."),
    )),
    (18, (
        ("I hope you had a pleasant day.", "I hope the evening treats you well."),
        ("A briefing on a day that's nearly over. Bold.",
         "The day is mostly done, but let's be thorough."),
        ("Planning your day now? There's hardly any left.",
         "The sun has finished its shift. You appear to be starting yours."),
        ("The day is over. This is less a briefing than an autopsy.",
         "Asking about the day now is like studying after the exam. You'd know."),
    )),
)


def is_briefing_request(text: str) -> bool:
    """Whether that is all that was said. "Good morning, open Spotify" is for the AI."""
    said = _CALL.sub("", re.sub(r"\s+", " ", text.strip()), count=1)
    return _ASKED.fullmatch(said.rstrip(" .!?,")) is not None


def greeting(now: datetime, name: str = "") -> str:
    part = "morning" if now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
    remarks = [lines for hour, lines in _REMARKS if hour <= now.hour][-1]
    return (
        f"Good {part}{f', {name}' if name else ''}. It's {clock(now.timestamp())} on "
        f"{now:%A, %B} {now.day}. {tone.pick(remarks)}"
    )


def _reminders(reminders: Reminders, now: datetime) -> str:
    waiting = reminders.waiting()
    if not waiting:
        return "You have no reminders."
    today = [r for r in waiting if datetime.fromtimestamp(r.due).date() <= now.date()]
    if not today:
        return f"You have no reminders today. Next is {waiting[0].describe(now.timestamp())}."
    rows = [r.describe(now.timestamp()) for r in today[:MAX_REMINDERS]]
    if more := len(today) - len(rows):
        rows.append(f"{more} more")
    return f"Today you have {join(rows)}."


def _battery(monitor: SystemMonitor) -> str:
    state = monitor.read()
    if state.battery_percent is None:
        return ""
    said = f"The battery is at {state.battery_percent:.0f}%"
    if state.plugged_in:
        return f"{said} and plugged in."
    if state.battery_percent <= LOW_BATTERY:
        return f"{said} and not plugged in, so do find the charger."
    return f"{said} and not plugged in."


def briefing_tool(
    reminders: Reminders, weather: Weather, monitor: SystemMonitor, place: Callable[[], str]
) -> Tool:
    def brief() -> str:
        try:
            sky = weather.today(place()) if place() else (
                "For the weather, add your town in Settings."
            )
        except ToolError as exc:
            sky = str(exc)  # The rest still works without it.
        now = datetime.now()
        return "\n\n".join(filter(None, [sky, _reminders(reminders, now), _battery(monitor)]))

    return Tool(
        TOOL, "Get today's weather, reminders and battery level.", brief,
        lambda: "Daily briefing", for_ai=False,
    )
