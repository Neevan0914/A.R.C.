"""Finds a command that starts with "Arc" in recognised speech."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Protocol

import numpy as np

_GREETING = r"(?:(?:hey|hay|hi|ok|okay|so|um|uh)[\s,.]+)?"
_START = r"(?:^|(?<=[.!?])\s+|(?<=\n))" + _GREETING
_PAUSE = r"[\s,.!?:;–—-]*"

# Spellings of "Arc" that hardly ever start an ordinary sentence. "Arch" and "Art"
# are common words, so they only count when a comma or full stop follows.
_CLEAR = re.compile(
    _START + r"(?:a\.\s?r\.\s?c\b\.?"
    r"|(?:arc|ark|arck|orc|ork|orck|orke|awk|auk|ock)(?!['’\-\w])"
    r"|arc(?=(?:open|close|clip|game|turn|play|type|what)\b)"  # sometimes written as one word
    r"|(?:arch|art)(?=\s*[,.!?:]))" + _PAUSE,
    re.IGNORECASE,
)

# Everyday words that "Arc" is mistaken for.
_CLOSE = re.compile(
    _START + r"(?:or|ord|ort|oak|bork|art|arch|arcs|park|bark|mark|hark|hawk|hawke|walk|fort|four"
    r"|fourth|port|org|ah|are|our|r)(?!['’\-\w])" + _PAUSE,
    re.IGNORECASE,
)

# "Arc" said on its own is short and often misheard. These only count when they
# are everything that was said, so that ordinary sentences don't trigger.
_ALONE = re.compile(
    r"(?:(?:hey|hay)[\s,]*)?(?:arc|ark|arck|orc|ork|orck|orke|arch|art|park|bark)[.,!?]*", re.IGNORECASE
)
_ALONE_CLOSE = re.compile(_CLOSE.pattern + "$", re.IGNORECASE)
_REPEATED = re.compile(r"\b(?:(?:arcade|arc)[\s.,!?]+)+(?=arc\b)", re.IGNORECASE)

_ACTION = re.compile(
    r"(?:please\s+|can you\s+|could you\s+)?"
    r"(?:open|close|clip|click|game|play|pause|resume|turn|search|find|look up|mute|unmute|skip|snap|minimi[sz]e"
    r"|maximi[sz]e|restore|show|switch|set|stop|start|launch|go to|bring|move|next|previous|tell me"
    r"|volume|remind|reminder|timer|snooze|cancel|wake me|list my"
    r"|type|dictate|remember|memori[sz]e|keep in mind|don['’]?t (?:let me )?forget|forget (?!it\b|about it\b|that$))"
    r"(?:s|ed|ped)?\b"
    r"|(?:please\s+)?(?:write (?:this|that|what i)|take (?:a )?dictation|dictation)\b"
    # A timer, such as "ten minute timer", and "what reminders do I have?"
    r"|(?:an? )?[\w-]+ (?:second|minute|hour) (?:[\w'’-]+ )?timer\b"
    r"|(?:what|which) (?:reminders|timers|alarms)\b"
    r"|(?:[\w'’]+ ){1,3}(?:mode|routine)[.!]*$",  # a routine, such as "homework mode"
    re.IGNORECASE,
)
_QUESTION = re.compile(
    r"(?:what|who|how|when|where|why)(?:['’]s|\s+(?:is|are|time|much|many|long|do))\b"
    r"|do you remember\b"
    # The screen: "what does this error mean?", "explain this" and "look at my screen".
    r"|what does (?:this|that|the)\b|what am i (?:looking|seeing)\b"
    r"|(?:explain|read|translate|summari[sz]e|describe|solve|look at|help(?: me)? with)"
    r" (?:this|these|my screen|the screen)\b"
    r"|(?:good )?morning[.!]*$|(?:brief me|(?:(?:my|the) )?(?:daily |morning )?briefing)\b", re.I,
)

# How strongly the second listen may lean towards hearing "Arc".
LENIENT, STRICT = 7.0, 5.0


def find_command(
    text: str, *, expected: bool = False, check: Callable[[float], bool] | None = None
) -> str | None:
    """The words after "Arc", "" if only "Arc" was said, or None without it.

    "Arc" has to start the speech or one of its sentences. When the first word only
    sounds like it, such as "or", it counts if the user has just pressed the mic button
    (`expected`), or if a request follows and `check`, a second listen, hears "Arc".
    """
    text = _REPEATED.sub("", text.strip())
    if _ALONE.fullmatch(text):
        return ""
    if match := _CLEAR.search(text):
        return text[match.end():].strip()
    if expected and _ALONE_CLOSE.fullmatch(text):
        return ""
    match = _CLOSE.match(text)
    if not match:
        return None
    rest = text[match.end():].strip()
    if expected:
        return rest
    if check and _ACTION.match(rest):
        return rest if check(LENIENT) else None
    if check and _QUESTION.match(rest):
        return rest if check(STRICT) else None
    return None


# How close the sound has to be to the "Arc" that the user taught.
ALONE, WITH_QUESTION, WITH_REQUEST, AFTER_BUTTON = 0.15, 0.17, 0.20, 0.22

# Common ways to start a sentence. When one of these was clearly heard, it was said.
_OPENING = re.compile(
    r"(?:awesome|also|all|alright|our|are|please|can|could|just|let['’]s|yes|yeah|no|then|and"
    r"|so)\b",
    re.IGNORECASE,
)


class Taught(Protocol):
    def match(self, samples: np.ndarray): ...


def find_taught(
    text: str, samples: np.ndarray, taught: Taught, transcribe: Callable[[np.ndarray], str],
    *, expected: bool = False,
) -> str | None:
    """Like find_command, for speech that wasn't written as "Arc" but may sound like the
    user's own. `text` is what it was written as.

    Many words sound close to "Arc". So without the mic button, it only counts on its
    own, or when a request follows.
    """
    if _is_request(text):
        return None  # "Open the door" has no word in front of the request.
    if not expected and _OPENING.match(text):
        return None
    match = taught.match(samples)
    if match.distance > (AFTER_BUTTON if expected else WITH_REQUEST):
        return None
    words = text.split(maxsplit=1)
    if len(words) < 2:
        return "" if expected or match.distance <= ALONE else None
    rest = words[1]
    if not _is_request(rest):
        # "Arc" may have melted into the next word, so listen again to what came after.
        rest = transcribe(samples[match.end:]).strip()
        if not _is_request(rest):
            return words[1] if expected else None
    # Questions often follow another short word, as in "Mom, what time is dinner?"
    if not expected and _QUESTION.match(rest) and match.distance > WITH_QUESTION:
        return None
    return rest


def _is_request(text: str) -> bool:
    return bool(_ACTION.match(text) or _QUESTION.match(text))
