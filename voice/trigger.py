"""Finds a command that starts with "Arc" in recognised speech."""

from __future__ import annotations

import re
from collections.abc import Callable

_GREETING = r"(?:(?:hey|hay|hi|ok|okay|so|um|uh)[\s,.]+)?"
_START = r"(?:^|(?<=[.!?])\s+|(?<=\n))" + _GREETING
_PAUSE = r"[\s,.!?:;–—-]*"

# Spellings of "Arc" that hardly ever start an ordinary sentence. "Arch" and "Art"
# are common words, so they only count when a comma or full stop follows.
_CLEAR = re.compile(
    _START + r"(?:a\.\s?r\.\s?c\b\.?"
    r"|(?:arc|ark|arck|orc|ork|orck|orke|awk|auk|ock)(?!['’\-\w])"
    r"|arc(?=(?:open|close|clip|game|turn|play|what)\b)"  # sometimes written as one word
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
    r"(?:open|close|clip|game|play|pause|resume|turn|search|find|look up|mute|unmute|skip|snap|minimi[sz]e"
    r"|maximi[sz]e|restore|show|switch|set|stop|start|launch|go to|bring|move|next|previous|tell me"
    r"|volume)(?:s|ed|ped)?\b"
    r"|(?:[\w'’]+ ){1,3}(?:mode|routine)[.!]*$",  # a routine, such as "homework mode"
    re.IGNORECASE,
)
_QUESTION = re.compile(r"(?:what|who|how|when|where|why)(?:['’]s|\s+(?:is|are|time|much|many|do))\b", re.I)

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
