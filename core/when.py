"""Understands when something should happen: "in 20 minutes" or "tomorrow at 5 PM".

Worked out here and not by the AI, because a small model makes mistakes with clocks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from core.tools import ToolError

_SMALL = ("one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
          "fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_MONTHS = ("january february march april may june july august september october november "
           "december").split()
_NUMBERS = {word: value for value, word in enumerate(_SMALL, 1)} | {
    word: value * 10 for value, word in enumerate(_TENS, 2)
}
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
LONGEST_DAYS = 366

_TEN_UP = rf"(?:(?:{'|'.join(_TENS)})(?:[\s-](?:{'|'.join(_SMALL[:9])}))?|{'|'.join(_SMALL[9:])})"
_WORD = rf"(?:{_TEN_UP}|{'|'.join(_SMALL[:9])})"
_N = rf"(?:\d+(?:\.\d+)?|{_WORD})"
_UNIT = r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|[smh])\b"
_SHARE = r"(?:three[\s-]quarters(?: of)? an|a quarter(?: of)? an|(?:a )?half(?: an?)?)"
_PIECE = (
    rf"(?:{_N}(?: and a half)?|a couple(?: of)?|{_SHARE}|an?)[\s-]*{_UNIT}(?: and a half)?"
)
DURATION = rf"(?:{_PIECE}(?:(?:,? and |,? ){_PIECE}){{0,3}})"

_AM_PM = r"(?:\s?[ap](?:\.\s?m\b\.?|m\b))"
HOUR = rf"(?:\d{{1,2}}(?!\d)|{'|'.join(_SMALL[9:12] + _SMALL[:9])})"
_NAMED = r"(?:noon|midday|midnight)"
_RELATIVE = (
    rf"(?:(?:half past|(?:a )?quarter (?:past|after|to|before|till)"
    rf"|{_N}(?: minutes?)? (?:past|to|before|till)) {HOUR}\b{_AM_PM}?)"
)
_PART = r"(?:\s(?:in the (?:morning|afternoon|evening)|at night))"
# These can only be a time. A bare "5" needs "at" in front of it.
_SURE = (
    rf"(?:{_NAMED}|{_RELATIVE}|{HOUR}(?::\d\d(?!\d)|\.\d\d(?!\d)|\s\d\d(?!\d)|\s{_TEN_UP}\b)?{_AM_PM}"
    rf"|{HOUR}:\d\d(?!\d)|{HOUR} o['’]?\s?clock){_PART}?"
)
_BARE = rf"(?:{HOUR}(?:[.\s]\d\d(?!\d)|\s{_TEN_UP}\b)?\b{_PART}?)"
_TIME = rf"(?:(?:(?:at|by|around)\s)?{_SURE}|(?:at|by|around)\s{_BARE})"
_DATE = (
    rf"(?:(?:on )?(?:{'|'.join(_MONTHS)}) \d{{1,2}}(?:st|nd|rd|th)?"
    rf"|(?:on )?(?:the )?\d{{1,2}}(?:st|nd|rd|th)?(?: of)? (?:{'|'.join(_MONTHS)}))"
)
_DAY = (
    rf"(?:{_DATE}|today|tonight|(?:tomorrow|this|(?:(?:on|this|next)\s)*"
    rf"(?:{'|'.join(_WEEKDAYS)}))(?:\s(?:morning|afternoon|evening|night))"
    rf"|tomorrow|(?:(?:on|this|next)\s)*(?:{'|'.join(_WEEKDAYS)}))\b"
)
WHEN = (
    rf"(?:(?:in|after)\s{DURATION}|{DURATION} from now|{_DAY},?\s{_TIME}|{_TIME},?\s{_DAY}"
    rf"|{_TIME}|{_DAY})"
)

_DURATION = re.compile(rf"(?:(?:in|after|for)\s)?({DURATION})(?: from now)?", re.I)
_PIECES = re.compile(
    rf"(?:(?P<n>{_N})(?P<plus> and a half)?|(?P<two>a couple(?: of)?)|(?P<share>{_SHARE})|an?)"
    rf"[\s-]*(?P<unit>{_UNIT})(?P<more> and a half)?", re.I,
)
_ANY = re.compile(
    rf"(?:for\s)?(?:{_DAY}(?:,?\s(?:{_TIME}|{_BARE}))?|(?:{_TIME}|{_BARE})(?:,?\s{_DAY})?)", re.I
)
_CLOCK = re.compile(rf"(?:(?:at|by|around)\s)?({_SURE}|{_BARE})", re.I)
_DAYS = re.compile(_DAY, re.I)
_PARTS = {"morning": 9, "afternoon": 15, "evening": 19, "night": 20, "tonight": 20}


@dataclass(frozen=True)
class When:
    due: float  # seconds since 1970, so changing the clock or time zone doesn't matter
    seconds: float | None = None  # the length, when one was given instead of a time


class NoTime(ToolError):
    """A day without a time, such as "tomorrow"."""


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return sum(_NUMBERS[word] for word in re.split(r"[\s-]+", text.lower()))


def seconds_in(text: str) -> float | None:
    """The length in "20 minutes" or "an hour and a half"."""
    match = _DURATION.fullmatch(text.strip())
    if not match:
        return None
    total = 0.0
    for piece in _PIECES.finditer(match[1]):
        amount = 1.0
        if piece["n"]:
            amount = _number(piece["n"])
        elif piece["two"]:
            amount = 2
        elif share := (piece["share"] or "").lower():
            amount = 0.75 if share[0] == "t" else 0.25 if "quarter" in share else 0.5
        if piece["plus"] or piece["more"]:
            amount += 0.5
        total += amount * _UNITS[piece["unit"][0].lower()]
    return total


def _time_of_day(text: str) -> tuple[int, int, bool]:
    """Hour, minute, and whether it could also be twelve hours later."""
    text = text.lower()
    if "midnight" in text:
        return 24, 0, False
    if "noon" in re.split(r"\W+", text) or "midday" in text:
        return 12, 0, False
    half = re.search(r"\s?([ap])(?:\.\s?m|m\b)", text)
    part = re.search(r"morning|afternoon|evening|night", text)
    minute = 0
    if match := re.match(
        rf"(half|(?:a )?quarter|{_N})(?: minutes?)? (past|after|to|before|till) ({HOUR})", text
    ):
        share, side, hour_text = match.groups()
        minute = 30 if share == "half" else 15 if "quarter" in share else int(_number(share))
        if side in ("to", "before", "till"):
            minute = -minute
    else:
        match = re.match(rf"({HOUR})(?:[:.\s](\d\d)(?!\d)|\s({_TEN_UP})\b)?", text)
        hour_text = match[1]
        minute = int(_number(match[2] or match[3])) if match[2] or match[3] else 0
    hour = int(_number(hour_text))
    if hour > 24 or abs(minute) > 59 or (half and not 1 <= hour <= 12):
        raise ToolError("That isn't a time on any clock I know.")
    unsure = False
    if half:
        hour = hour % 12 + (12 if half[1] == "p" else 0)
    elif 1 <= hour <= 12 and not hour_text.startswith("0"):
        if part:
            late = part[0] != "morning"
            hour = hour % 12 + (12 if late else 0)
            if part[0] == "night" and hour == 12:
                hour = 24
        else:
            hour, unsure = hour % 12, True
    if minute < 0:
        hour, minute = hour - 1, minute + 60
        if hour < 0:
            hour += 12 if unsure else 24
    return hour, minute, unsure


def parse_when(text: str, now: datetime | None = None) -> When | None:
    """None when `text` isn't a time. Raises ToolError for one that can't be used."""
    now = now or datetime.now()
    text = re.sub(r"\s+", " ", text).strip(" ,")
    seconds = seconds_in(text)
    if seconds is not None:
        if not 1 <= seconds <= LONGEST_DAYS * 86400:
            raise ToolError("I can only set one between a second and a year from now.")
        return When(now.timestamp() + seconds, seconds)
    if not _ANY.fullmatch(text.rstrip(".!")) and not _ANY.fullmatch(text):
        return _parse_date(text, now)
    day = _DAYS.search(text)
    said = day[0].lower() if day else ""
    clock = _CLOCK.search(re.sub(r"^for ", "", text.replace(day[0], "", 1) if day else text, flags=re.I).strip(" ,"))
    part = next((p for p in _PARTS if said.endswith(p)), "")

    if clock:
        spoken = clock[1]
        if part and not re.search(r"in the|at night", spoken, re.I):
            # "Tonight at 8" is 8 in the evening.
            spoken += " at night" if part in ("night", "tonight") else f" in the {part}"
        hour, minute, unsure = _time_of_day(spoken)
    elif part:
        hour, minute, unsure = _PARTS[part], 0, False
    else:
        raise NoTime("At what time?")

    def on(days: int, later: int = 0) -> datetime:
        start = datetime(now.year, now.month, now.day)
        return start + timedelta(days=days, hours=hour + later, minutes=minute)

    month = next((i for i, name in enumerate(_MONTHS, 1) if name in said), None)
    if month:
        later = 12 if unsure and hour < 7 else 0
        for year in (now.year, now.year + 1):
            try:
                date = datetime(year, month, int(re.search(r"\d+", said)[0]))
            except ValueError:
                continue
            due = date + timedelta(hours=hour + later, minutes=minute)
            if due > now:
                return When(due.timestamp())
        raise ToolError(f"“{day[0]}” isn't a day I can find in the calendar.")
    weekday = next((i for i, name in enumerate(_WEEKDAYS) if name in said), None)
    if weekday is not None or "tomorrow" in said:
        # With a day but no AM or PM: 7 to 11 is the morning, 12 to 6 the afternoon.
        later = 12 if unsure and hour < 7 else 0
        days = 1 if weekday is None else (weekday - now.weekday()) % 7
        if weekday is not None and (
            on(days, later) <= now or ("next" in said and days < 2)
        ):
            days += 7
        due = on(days, later)
    else:
        later = (0, 12) if unsure else (0,)
        options = [on(0, extra) for extra in later]
        if not said:
            options += [on(1, extra) for extra in later]
        if unsure and not said:
            # "At 2", said during the day, is never about the middle of the night.
            soon = now + timedelta(hours=6)
            options = [o for o in options if o.hour >= 6 or o <= soon]
        due = next((option for option in options if option > now), None)
        if due is None:
            raise ToolError("That time has already passed.")
    return When(due.timestamp())


def _parse_date(text: str, now: datetime) -> When | None:
    """Dates such as 2027-01-05 09:00, which the AI may write."""
    try:
        due = datetime.fromisoformat(text)
    except ValueError:
        return None
    if len(text) <= 10:
        raise NoTime("At what time?")
    if not 0 < due.timestamp() - now.timestamp() <= LONGEST_DAYS * 86400:
        raise ToolError("That time has already passed, or is more than a year away.")
    return When(due.timestamp())


def clock(due: float) -> str:
    moment = datetime.fromtimestamp(due)
    return f"{moment.hour % 12 or 12}:{moment:%M} {'AM' if moment.hour < 12 else 'PM'}"


def moment(due: float, now: datetime | None = None) -> str:
    """For a sentence: "at 5:20 PM", "tomorrow at 9:00 AM", "on Friday, January 8 at …"."""
    day = datetime.fromtimestamp(due).date()
    days = (day - (now or datetime.now()).date()).days
    if days in (-1, 0, 1):
        return f"{ {-1: 'yesterday ', 0: '', 1: 'tomorrow '}[days]}at {clock(due)}"
    return f"on {day:%A, %B} {day.day} at {clock(due)}"


def length(seconds: float) -> str:
    """"1 hour and 20 minutes"."""
    left, pieces = round(seconds), []
    for name, size in (("day", 86400), ("hour", 3600), ("minute", 60), ("second", 1)):
        count, left = divmod(left, size)
        if count:
            pieces.append(f"{count} {name}{'' if count == 1 else 's'}")
    if not pieces:
        return "0 seconds"
    return " and ".join(filter(None, (", ".join(pieces[:-1]), pieces[-1])))
