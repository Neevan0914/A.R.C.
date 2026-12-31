"""The phrases of dictation: "Arc, type this" starts it and "Arc, stop" ends it.

In between, everything is text to type. No other phrase is acted on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from core.game_mode import CALL
from voice.trigger import find_command

_PLEASE = r"(?:(?:please|can you|could you)\s+)?"
_END = r"(?:[\s,]+(?:please|for me|now))*[\s.!?:]*"
_THIS = r"(?:type|write)\s+(?:this|that|what(?:ever)? i(?:['’]?m)? say(?:ing)?)(?:\s+out)?"
_START = re.compile(
    CALL + _PLEASE
    + rf"(?:{_THIS}|type|dictate(?:\s+this)?|(?:start|begin|take)(?:\s+an?)?\s+(?:dictation"
    r"|dictating|typing)|dictation(?:\s+mode)?)"
    r"(?:\s+(?:here|(?:in|into)\s+(?:here|this|this\s+(?:app|box|window))))?" + _END,
    re.IGNORECASE,
)
_NAMED = re.compile(
    CALL + _PLEASE + rf"(?:{_THIS})\s+(?:in|into)\s+(?:my\s+|the\s+)?"
    r"(?P<app>[\w.+&'’-]+(?:\s[\w.+&'’-]+){0,2}?)" + _END,
    re.IGNORECASE,
)
# "Type" and the words in one breath.
_WORDS = re.compile(
    CALL + _PLEASE + r"type\b(?!['’\-]|\s+of\b)"
    r"(?:\s+(?:this|the following)\b)?[\s,.:;–—-]*(?P<words>\S.*)",
    re.IGNORECASE | re.DOTALL,
)
_WORDS_TYPED = re.compile(CALL + _PLEASE + r"type(?:\s+this)?\s*:\s*(?P<words>\S.*)", re.I | re.S)

_STOP = (
    r"(?:please\s+)?(?:stop(?:ped|s)?(?:\s+(?:it|that|typing|writing|dictating|dictation|listening))?"
    r"|(?:end|finish|cancel|quit)\s+(?:the\s+)?(?:typing|writing|dictating|dictation))"
    r"(?:\s+(?:now|please))*[\s.!?]*"
)
_STOPS = re.compile(_STOP, re.IGNORECASE)
_DONE = re.compile(
    rf"(?:{_STOP}|(?:that['’]?s|that is)\s+(?:all|it|enough)|(?:i['’]?m\s+)?(?:done|finished)"
    r"|cancel|never\s?mind)[\s.!?]*",
    re.IGNORECASE,
)
# The recognizer turns an "Arc, stop" into this. Nobody says it on purpose.
_BABBLE = re.compile(r"(?:\b(?:arc|arcade)\b[\s.,!?]*){3}", re.IGNORECASE)
_NAME = r"(?:a\.\s?r\.\s?c\b\.?|(?:arc|ark|arck|orc|ork)\b(?!['’-])|arc(?=stop))"
_LONE = re.compile(rf"(?:(?:hey|ok|okay)[\s,]+)?{_NAME}[\s.,!?]*", re.IGNORECASE)
_TAIL = re.compile(rf"(?:^|(?<=[\s.,!?])){_NAME}[\s,.!?]*{_STOP}$", re.IGNORECASE)


@dataclass(frozen=True)
class Start:
    said: str
    words: str = ""  # what to type first, when it was said in the same breath
    app: str = ""  # the app that was named, or "" for the one in use
    typed: bool = False  # asked for in the message box, not aloud


def find_dictation(text: str, *, typed: bool = False) -> Start | None:
    """Typed messages need a colon before the words, because "type error in my code"
    is far more likely to be a question for the AI."""
    text = text.strip()
    if _START.fullmatch(text):
        return Start(text, typed=typed)
    if match := _NAMED.fullmatch(text):
        return Start(text, app=match["app"].rstrip("."), typed=typed)
    if match := (_WORDS_TYPED if typed else _WORDS).fullmatch(text):
        words = clean(match["words"])
        if words:
            return Start(text, words[0].upper() + words[1:], typed=typed)
    return None


def clean(text: str) -> str:
    """One line without control characters. A line break would send a chat message or run
    a command, so it is never typed."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def is_lone_arc(text: str) -> bool:
    """Only "Arc", which may be the start of "Arc, stop" with a pause in it."""
    return _LONE.fullmatch(text) is not None


def is_stop(text: str) -> bool:
    """What may follow "Arc" to end the dictation."""
    return _DONE.fullmatch(text) is not None


def ends_like_stop(text: str) -> bool:
    """Whether "stop" follows one other word, which may be the user's own "Arc"."""
    words = text.split(maxsplit=1)
    return len(words) == 2 and _STOPS.fullmatch(words[1]) is not None


def split_stop(text: str) -> tuple[str, bool]:
    """What to type, and whether "Arc, stop" came after it."""
    if match := _BABBLE.search(text):
        return text[:match.start()].rstrip(" ,"), True
    rest = find_command(text)
    if rest and text.endswith(rest) and is_stop(rest) and _LONE.fullmatch(text[:-len(rest)]):
        return "", True
    # Words that "Arc" is mistaken for, such as "or", need a clear "stop" and nothing else.
    rest = find_command(text, expected=True)
    if rest and _STOPS.fullmatch(rest) and len(text.split()) - len(rest.split()) == 1:
        return "", True
    if match := _TAIL.search(text):
        return text[:match.start()].rstrip(" ,"), True
    return text, False


_ARC = re.compile(r"arcs?", re.IGNORECASE)


def has_arc(text: str) -> bool:
    return any(_ARC.fullmatch(_bare(word)) for word in text.split())


def without_lean(words: str, plain: str) -> str:
    """`words` with every "Arc" replaced by what `plain` has in that place. `plain` is a
    neutral listen to the same speech, which goes on with the "Arc, stop" that ended it."""
    ours, theirs = words.split(), plain.split()
    result = []
    for _, start, end, other, other_end in SequenceMatcher(
        None, [_bare(w) for w in ours], [_bare(w) for w in theirs], autojunk=False
    ).get_opcodes():
        mine, heard = ours[start:end], theirs[other:other_end]
        if not has_arc(" ".join(mine)):
            result += mine
        elif end < len(ours):  # the same stretch of speech, so take all of it
            result += heard or mine
        else:  # what was heard may include the "Arc, stop"
            heard += mine[len(heard):]
            result += [h if has_arc(m) else m for m, h in zip(mine, heard)]
    return " ".join(result)


def _bare(word: str) -> str:
    return re.sub(r"[^\w'’]", "", word).casefold()
