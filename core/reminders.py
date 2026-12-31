"""Reminders and timers: "Arc, remind me in 20 minutes to eat".

The usual phrases are recognised here and not by the AI, so they are quick, exact, and
work during a game without loading it. The AI has the same actions for everything else.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from core import tone
from core.app_closer import join
from core.game_mode import CALL
from core.tools import Tool, ToolError
from core.when import (
    DURATION, HOUR, LONGEST_DAYS, WHEN, NoTime, When, clock, length, moment, parse_when, seconds_in,
)

log = logging.getLogger(__name__)

MAX_REMINDERS = 50
MAX_ABOUT = 200
SNOOZE = 600.0
LATE = 90.0  # seconds after which it says that a reminder is late

REMINDER, TIMER, ALARM = "reminder", "timer", "alarm"

_QUIPS: tone.Lines = (
    (
        "I hope that is convenient.",
        "Do let me know if you'd like more time.",
        "At your service, as always.",
    ),
    (
        "Consider yourself reminded.",
        "Punctual as ever, if I may say so.",
        "My part is done. The rest is yours.",
        "Do try to look surprised.",
    ),
    (
        "Yes, already. Time does that.",
        "I know, I'm as thrilled as you are.",
        "Feel free to sigh loudly. I'll wait.",
        "You did ask for this. I have it in writing.",
    ),
    (
        "We both know you'd forgotten.",
        "I'll pretend to believe you're getting up.",
        "Ignore me if you like. You'd only be proving my point.",
        "Without me, you'd have missed it. Do reflect on that.",
    ),
)
_SET_QUIPS: tone.Lines = (
    ("", "", "It will be my pleasure."),
    (
        "", "", "Consider it remembered.", "One of us had to keep track.",
        "I never forget. It's rather a burden.",
    ),
    (
        "", "Your memory may take the rest of the day off.",
        "I'll remember, so you needn't strain yourself.",
        "Remembering things for you is what I live for, apparently.",
    ),
    (
        "Outsourcing your memory now, are we? Wise.",
        "We both know what happens if I leave it to you.",
        "A goldfish could manage this, but here we are.",
        "I'll remember. Someone in this room should.",
    ),
)
_NOTHING_SET: tone.Lines = (
    ("Your time is your own.",),
    ("You are, for once, entirely free.",),
    ("A schedule as empty as it is suspicious.",),
    ("Either you're wonderfully free, or you've forgotten to tell me. I know my guess.",),
)


@dataclass(frozen=True)
class Reminder:
    id: int
    kind: str
    about: str  # "to eat", "about the oven", "that ...", or a timer's name such as "pizza"
    due: float
    seconds: float | None = None

    @property
    def title(self) -> str:
        """Short, for a list."""
        if self.kind == TIMER:
            return f"{self.about or _adjective(self.seconds)} timer".capitalize()
        if self.kind == ALARM:
            return "Alarm"
        about = re.sub(r"^(?:to|about|that|of) ", "", yours(self.about), flags=re.I)
        return about[:1].upper() + about[1:] or "Reminder"

    @property
    def name(self) -> str:
        """For a sentence, such as "your pizza timer"."""
        if self.kind == TIMER:
            return f"your {self.about or _adjective(self.seconds)} timer"
        if self.kind == ALARM:
            return f"your alarm {moment(self.due)}"
        return f"your reminder {yours(self.about)}".rstrip() + f" {moment(self.due)}"

    def describe(self, now: float) -> str:
        """Its name, and for a timer how long it still runs."""
        left = f", with {length(max(1, self.due - now))} left" if self.kind == TIMER else ""
        return self.name + left

    def announcement(self) -> str:
        """What A.R.C. says when it is due. Always the same for the same reminder and
        level of sarcasm, so that it can be recorded ahead of time."""
        quips = tone.at_level(_QUIPS)
        if self.kind == TIMER:
            said = f"{self.name[0].upper()}{self.name[1:]} is done."
        elif self.kind == ALARM:
            said = f"It's {clock(self.due)}. Your alarm, as requested."
        elif self.about.lower().startswith("to "):
            said = f"It's time {yours(self.about)}."
        elif self.about:
            said = f"You asked me to remind you {yours(self.about)}."
        else:
            said = "This is the reminder you asked for."
        return f"{said} {quips[self.id % len(quips)]}"

    def late_announcement(self) -> str:
        return (
            f"This was due {moment(self.due)}, while I was closed or the computer was asleep. "
            f"{self.announcement()}"
        )


@dataclass(frozen=True)
class Request:
    """What the user wants, taken from what they said."""

    action: str  # "set", "ask" for the time, "repeat", "list", "cancel" or "snooze"
    kind: str = REMINDER
    about: str = ""
    when: str = ""


def _adjective(seconds: float | None) -> str:
    """"10-minute", for in front of "timer"."""
    words = length(seconds or 0).split(" and ")
    if len(words) == 1 and "," not in words[0]:
        count, unit = words[0].split()
        return f"{count}-{unit.removesuffix('s')}"
    return length(seconds or 0)


_YOURS = {
    "my": "your", "mine": "yours", "me": "you", "myself": "yourself", "i": "you",
    "i'm": "you're", "i've": "you've", "i'll": "you'll", "i'd": "you'd",
}


def yours(text: str) -> str:
    """"to call my mum" becomes "to call your mum"."""
    text = text.replace("’", "'")
    text = re.sub(r"\bI am\b", "you are", text, flags=re.I)
    text = re.sub(r"\bI was\b", "you were", text, flags=re.I)
    return re.sub(
        r"\b(?:i'(?:m|ve|ll|d)|my|mine|me|myself|i)\b(?!\.\w)",
        lambda m: _YOURS[m[0].lower()], text, flags=re.I,
    )


_POLITE = r"(?:(?:please|can you|could you|would you|will you|i need you to|i want you to)\s)*"
_SET = r"(?:(?:set|start|make|create|add|give me|put|begin|run|schedule)(?: up| on)?(?: me)?\s)"
_REMIND = re.compile(rf"{_POLITE}remind me(?P<again> again)?\b[\s,]*(?P<rest>.*)", re.I | re.S)
_SET_REMINDER = re.compile(
    rf"{_POLITE}{_SET}?(?:(?:a|an|another)\s)?(?:(?P<length>{DURATION})\s)?reminder\b[\s,]*"
    r"(?P<rest>.*)", re.I | re.S,
)
_SET_ALARM = re.compile(
    rf"{_POLITE}(?:{_SET}(?:(?:a|an|another|my|the)\s)?alarm|wake me(?: up)?)\b[\s,]*(?P<rest>.*)",
    re.I | re.S,
)
_SET_TIMER = re.compile(
    rf"{_POLITE}{_SET}?(?:(?:a|an|another|the|my)\s)?(?:"
    rf"(?P<l1>{DURATION})[\s-](?:(?P<n1>[\w'’-]+(?: [\w'’-]+)?)\s)?(?:timer|countdown)"
    r"(?: (?:for|called|named) (?P<n2>.+))?"
    rf"|(?:(?P<n3>(?!set|start|cancel|stop|how|what|my|the)[\w'’-]+(?: [\w'’-]+)?)\s)?"
    rf"(?:timer|countdown),?(?: (?:for|of|to|with))? (?P<l2>{DURATION})"
    r"(?:,? (?:for|called|named) (?P<n4>.+))?)", re.I,
)
_BARE_TIMER = re.compile(
    rf"{_POLITE}{_SET}(?:(?:a|an|another|the|my)\s)?"
    r"(?:(?P<name>[\w'’-]+(?: [\w'’-]+)?)\s)?(?:timer|countdown)", re.I,
)
_KINDS = r"(?:reminder|timer|alarm|countdown)s?"
_LIST = re.compile(
    rf"(?:(?:what|which) (?:(?:are|is) )?(?:my |the )?(?:active )?{_KINDS}(?: and {_KINDS})?"
    r"(?: (?:do i have|have i(?: got)?|are (?:there|set|on|running)|did i set))?(?: set| running)?"
    rf"|(?:list|show|tell)(?: me)? (?:all )?(?:of )?(?:my |the )?{_KINDS}(?: and {_KINDS})?"
    rf"|do i have (?:any|a) {_KINDS}(?: set| running)?"
    rf"|(?:how long|how much time)(?: (?:is|do i have))? (?:left|remaining)"
    rf"(?: (?:on|for|in|until) (?:my |the )?(?:[\w'’-]+ ){{0,3}}{_KINDS})?"
    rf"|how(?:['’]s| is) (?:my |the )(?:[\w'’-]+ ){{0,3}}timer(?: doing)?)", re.I,
)
_CANCEL = re.compile(
    rf"{_POLITE}(?:cancel|stop|delete|remove|clear|forget|turn off|end|drop)\s"
    r"(?P<all>(?:all|every)(?: (?:of )?(?:my|the))?\s|both(?: (?:my|the))?\s)?(?:(?:my|the|that|this)\s)?"
    rf"(?P<before>(?:(?!about\b)[\w'’:.-]+ ){{0,4}}?)(?P<kind>{_KINDS})(?: and (?P<too>{_KINDS}))?"
    r"(?P<after> .+)?", re.I,
)
_SNOOZE = re.compile(
    rf"{_POLITE}snooze(?: (?:it|that|this|(?:the|my) (?:reminder|timer|alarm)))?"
    rf"(?:,? (?:for )?(?P<length>(?:in )?{DURATION}))?", re.I,
)
_REPEAT = re.compile(
    r"\b(?:every|each) (?:\S+ )?(?:day|morning|afternoon|evening|night|hour|week|month|minute"
    r"|second|weekday|weekend|mon|tues|wednes|thurs|fri|satur|sun)\w*\b"
    r"|\b(?:every|each) (?:hour|half|\d|other)|\b(?:daily|hourly|weekly)$|\bon weekdays\b", re.I,
)
_AT_START = re.compile(rf"(?:for )?({WHEN})(?![\w:])[\s,]*(.*)", re.I | re.S)
_AT_END = re.compile(rf"(.*?)(?:^|[\s,]+)(?:for )?({WHEN})", re.I | re.S)
_CALL = re.compile(CALL, re.I)


def _split(rest: str) -> tuple[str, str]:
    """The time and the subject, in "at 5 to eat" and in "to eat at 5"."""
    start = _AT_START.fullmatch(rest)
    if start and re.fullmatch(r"\S+(?: \S+)?", start[1]) and _day_only(start[1]):
        # "Tomorrow to eat at 5"
        if (end := _AT_END.fullmatch(start[2])) and not _day_only(end[2]):
            return f"{start[1]} {end[2]}", end[1]
    if start:
        return start[1], start[2]
    end = _AT_END.fullmatch(rest)
    return (end[2], end[1]) if end else ("", rest)


def _day_only(text: str) -> bool:
    try:
        parse_when(text)
    except NoTime:
        return True
    except ToolError:
        pass
    return False


def _about(text: str) -> str:
    text = text.strip(" ,.!?")
    if text and not re.match(r"(?:to|about|that|of)\s", text, re.I):
        text = f"about {text}"
    return text[:1].lower() + text[1:] if text else ""


def find_request(text: str) -> Request | None:
    """The request, or None when the message is about something else."""
    text = re.sub(r"\s+", " ", _CALL.sub("", text.strip(), count=1))
    text = re.sub(r"[\s,]+please[\s.!?]*$", "", text, flags=re.I).rstrip(" !?,")
    text = re.sub(r"(?<![ap]\.m)\.+$", "", text, flags=re.I)

    if _LIST.fullmatch(text):
        return Request("list")
    if match := _SNOOZE.fullmatch(text):
        return Request("snooze", when=match["length"] or "")
    if match := _CANCEL.fullmatch(text):
        every = match["all"] or match["too"]
        kind = match["kind"].lower().rstrip("s").replace("countdown", TIMER)
        return Request(
            "cancel", "" if match["too"] else kind,
            "all" if every else f"{match['before']}{match['after'] or ''}".strip(),
        )
    if match := _SET_TIMER.fullmatch(text):
        name = next(filter(None, (match[n] for n in ("n1", "n2", "n3", "n4"))), "")
        name = re.sub(r"^(?:my|the|a|an) ", "", name, flags=re.I)
        return Request("set", TIMER, name, match["l1"] or match["l2"])
    if match := _BARE_TIMER.fullmatch(text):
        return Request("ask", TIMER, match["name"] or "")

    kind, given = REMINDER, ""
    if match := _REMIND.fullmatch(text):
        if not re.match(
            rf"(?:to|that|(?:every|each)|{WHEN})\b|(?:about|of)\s.*\b{WHEN}$", match["rest"], re.I
        ):
            if match["again"] and not match["rest"]:
                return Request("snooze")
            return None  # "Remind me what a noun is"
    elif match := _SET_REMINDER.fullmatch(text):
        given = match["length"] or ""
    elif match := _SET_ALARM.fullmatch(text):
        kind = ALARM
    else:
        return None
    rest = match["rest"]
    if match.re is not _REMIND:  # "An alarm for 7"
        rest = re.sub(rf"^for (?={HOUR}\b)(?!{DURATION})", "at ", rest, flags=re.I)
    if _REPEAT.search(rest):
        return Request("repeat")
    when, about = (given, rest) if given else _split(rest)
    about = _about(about)
    if kind == ALARM and about:
        kind = REMINDER
    if when and not about and "again" in match.re.groupindex and match["again"]:
        return Request("snooze", when=when)
    if not when or _day_only(when):
        return Request("ask", kind, about, when)
    return Request("set", kind, about, when)


class Reminders:
    """Everything that is waiting, also after a restart. Used from several threads."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._waiting: list[Reminder] = []
        self._last: Reminder | None = None  # the latest that was due, for "snooze"
        self._asked: Request | None = None  # what still needs a time
        self._next_id = 1
        self._load()

    # What waits

    def waiting(self) -> list[Reminder]:
        """Soonest first."""
        with self._lock:
            return sorted(self._waiting, key=lambda r: r.due)

    def take_due(self) -> list[Reminder]:
        """Remove and return what is due now."""
        with self._lock:
            now = time.time()
            due = [r for r in self.waiting() if r.due <= now]
            if due:
                self._waiting = [r for r in self._waiting if r.due > now]
                self._last = due[-1]
                self._save()
            return due

    def add(self, kind: str, about: str, when: When) -> tuple[Reminder, bool]:
        """Returns the reminder, and whether it was saved for after a restart."""
        with self._lock:
            if len(self._waiting) >= MAX_REMINDERS:
                raise ToolError(f"There are {MAX_REMINDERS} reminders already. Cancel one first.")
            reminder = Reminder(self._next_id, kind, about[:MAX_ABOUT], when.due, when.seconds)
            self._next_id += 1
            self._waiting.append(reminder)
            return reminder, self._save()

    def remove(self, reminder_id: int) -> None:
        with self._lock:
            self._waiting = [r for r in self._waiting if r.id != reminder_id]
            self._save()

    # Actions. Each returns what really happened.

    def set(self, kind: str, about: str, when: str) -> str:
        parsed = parse_when(when)
        if parsed is None:
            raise ToolError(
                f"I couldn't work out when “{when}” is. I understand times such as “in 20 "
                "minutes”, “at 5 PM” or “Friday at 9 AM”."
            )
        if kind == TIMER and parsed.seconds is None:
            kind, about = REMINDER, _about(about) if about else ""
        reminder, saved = self.add(kind, about, parsed)
        at = moment(reminder.due)
        if kind == TIMER:
            named = f"{about} timer" if about else "timer"
            said = f"Your {named} is set for {length(parsed.seconds)}."
        elif kind == ALARM:
            said = (
                f"Your alarm is set for {re.sub('^(?:at|on) ', '', at)}. Leave the computer "
                "awake, or I'll sleep through it too."
            )
        else:
            said = f"I'll remind you {yours(about)}".rstrip() + f" {at}."
        if not saved:
            said += " I couldn't save it, so it only counts while I stay open."
        return said

    def describe(self) -> str:
        waiting = self.waiting()
        if not waiting:
            return f"Nothing is set. {tone.pick(_NOTHING_SET)}"
        now = time.time()
        rows = [r.describe(now) for r in waiting]
        return f"You have {join(rows)}." if len(rows) == 1 else "You have:\n" + "\n".join(
            f"- {row}" for row in rows
        )

    def cancel(self, which: str, kind: str = "") -> str:
        with self._lock:
            waiting = self.waiting()
            found = [r for r in waiting if not kind or r.kind == kind]
            if kind == REMINDER and not found:
                found = [r for r in waiting if r.kind == ALARM]
            words = set(re.findall(r"\w+", yours(which.lower())))
            every = words & {"all", "everything", "every", "both"}
            words -= {
                "all", "everything", "every", "both", "my", "your", "the", "a", "to", "about",
                "for", "at", "that", "of", "one", "reminder", "reminders", "timer", "timers",
                "alarm", "alarms", "called", "named",
            }
            if words:
                # Numbers may be spoken as words, as in "ten minute timer".
                for match in re.finditer(DURATION, which, re.I):
                    words -= set(re.findall(r"\w+", match[0].lower()))
                    words |= set(re.findall(r"\w+", _adjective(seconds_in(match[0])).lower()))
                found = [
                    r for r in found
                    if words <= set(re.findall(r"\w+", f"{r.title} {r.name}".lower()))
                ]
            if not found:
                what = kind or "reminder or timer"
                raise ToolError(
                    f"I have no {what} like that." if waiting else "Nothing is set, so there is "
                    "nothing to cancel."
                )
            if len(found) > 1 and not every:
                raise ToolError(f"Which one? There is {join([r.name for r in found])}.")
            gone = {r.id for r in found}
            self._waiting = [r for r in self._waiting if r.id not in gone]
            self._save()
        return f"Cancelled {join([r.name for r in found])}."

    def snooze(self, when: str) -> str:
        last = self._last
        if last is None:
            raise ToolError("There's nothing to snooze.")
        parsed = parse_when(when) if when else When(time.time() + SNOOZE, SNOOZE)
        if parsed is None:
            raise ToolError("I couldn't work out for how long.")
        kind = REMINDER if last.kind == ALARM or parsed.seconds is None else last.kind
        about = last.about
        if last.kind == TIMER and kind == REMINDER:
            about = f"about {last.about or 'your'} timer"
        self.add(kind, about, parsed)
        return f"Very well. I'll be back {moment(parsed.due)}."

    # Requests in the user's own words

    def find(self, text: str) -> Request | None:
        """The request in a message, also when it answers "At what time?"."""
        asked, self._asked = self._asked, None
        request = find_request(text)
        if request is None and asked:
            answer = re.sub(r"[\s,]+please$", "", _CALL.sub("", text.strip()).rstrip(" !?."), flags=re.I)
            if asked.when and not re.search(DURATION, answer, re.I):
                answer = f"{asked.when} {answer}"  # "tomorrow", then "at 5"
            try:
                parsed = parse_when(answer)
                usable = parsed and (asked.kind != TIMER or parsed.seconds is not None)
            except NoTime:
                usable = False
            except ToolError:
                usable = True  # A time that can't be used. Setting it will say why.
            if usable:
                return Request("set", asked.kind, asked.about, answer)
        if request and request.action == "list" and "timer" not in text.lower():
            # "How much time is left?" may well be about the game.
            if re.match(r".*\bhow (?:long|much)", text, re.I) and not self._waiting:
                return None
        return request

    def tool_for(self, request: Request) -> tuple[Tool, dict] | None:
        """The action for a request, and how the AI would have asked for it."""
        kind, about, when = request.kind, request.about, request.when
        if request.action == "set":
            return Tool(
                "set_reminder", "", lambda: self.set(kind, about, when),
                lambda: f"Set {'an' if kind == ALARM else 'a'} {kind}: {when}",
            ), {"when": when, "about": about or kind}
        if request.action == "snooze":
            return Tool(
                "set_reminder", "", lambda: self.snooze(when), lambda: "Snooze"
            ), {"when": when or "in 10 minutes", "about": "the same again"}
        if request.action == "cancel":
            return Tool(
                "cancel_reminder", "", lambda: self.cancel(about, kind),
                lambda: f"Cancel {about} {kind or REMINDER}".replace("  ", " "),
            ), {"which": f"{about} {kind}".strip() or "all"}
        if request.action == "list":
            return Tool(
                "list_reminders", "", self.describe, lambda: "List reminders and timers"
            ), {}
        return None

    def reply(self, request: Request) -> str:
        """The answer to a request that can't be done as it is."""
        if request.action == "repeat":
            return (
                "I can only remind you once, not again and again, so nothing is set. Try "
                "“remind me at 5 PM to eat”."
            )
        self._asked = request
        if request.kind == TIMER:
            return "For how long?"
        return "At what time?" if request.when else "When would you like that?"

    @staticmethod
    def quip(request: Request) -> str:
        return tone.pick(_SET_QUIPS) if request.action == "set" else ""

    # Saving

    def _load(self) -> None:
        if self._path is None:
            return
        try:
            rows = json.loads(self._path.read_text("utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.warning("The saved reminders could not be read: %s", exc)
            return
        latest = time.time() + (LONGEST_DAYS + 1) * 86400
        for row in rows[:MAX_REMINDERS] if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            kind, about = row.get("kind"), row.get("about")
            due, seconds = row.get("due"), row.get("seconds")
            if (
                kind in (REMINDER, TIMER, ALARM) and isinstance(about, str)
                and type(due) in (int, float) and 0 < due < latest
                and (type(seconds) in (int, float) and 0 < seconds < latest
                     or seconds is None and kind != TIMER)
            ):
                self._waiting.append(
                    Reminder(self._next_id, kind, about[:MAX_ABOUT], due, seconds)
                )
                self._next_id += 1

    def _save(self) -> bool:
        if self._path is None:
            return False
        rows = [asdict(r) for r in self._waiting]
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temp = self._path.with_suffix(".tmp")
            temp.write_text(json.dumps(rows, indent=2), "utf-8")
            os.replace(temp, self._path)
        except OSError as exc:
            log.error("Could not save the reminders: %s", exc)
            return False
        return True


def reminder_tools(reminders: Reminders) -> list[Tool]:
    """The same actions, for requests that only the AI understands."""

    def set_reminder(when: str, about: str) -> str:
        kind = about.strip(" .").lower()
        if kind in (REMINDER, TIMER, ALARM):
            return reminders.set(kind, "", when)
        return reminders.set(REMINDER, _about(about), when)

    return [
        Tool(
            "set_reminder",
            "Set a reminder, timer or alarm. If the user didn't say when, ask them first.",
            set_reminder,
            lambda when, about: f"Set a reminder: {when}",
            {
                "when": {"type": "string", "description": "When, in the user's words, for "
                         "example: in 20 minutes, at 5 PM, tomorrow at 9 AM"},
                "about": {"type": "string", "description": "What for, starting with to or "
                          "about, for example: to eat. Or just: timer, alarm"},
            },
        ),
        Tool(
            "list_reminders",
            "List the reminders, timers and alarms that are set, and the time left.",
            reminders.describe,
            lambda: "List reminders and timers",
        ),
        Tool(
            "cancel_reminder",
            "Cancel a reminder, timer or alarm.",
            reminders.cancel,
            lambda which: f"Cancel reminder: {which}",
            {"which": {"type": "string", "description": "What it is about, or: all"}},
        ),
    ]
