"""Finds a command that starts with "Arc" in recognised speech."""

from __future__ import annotations

import re

# Speech recognition often writes "Arc" as "Ark". "Arch" and "Art" are common
# words, so they only count when a pause (a comma or full stop) follows.
_TRIGGER = re.compile(
    r"(?:^|(?<=[.!?])\s+|(?<=\n))"
    r"(?:(?:hey|hi|ok|okay|so|um|uh)[\s,.]+)?"
    r"(?:a\.\s?r\.\s?c\b\.?|(?:arc|ark|arck)(?!['’\-\w])|(?:arch|art)(?=\s*[,.!?:]))"
    r"[\s,.!?:;–—-]*",
    re.IGNORECASE,
)

# "Arc" said on its own is short and often misheard. These only count when they
# are everything that was said, so that ordinary sentences don't trigger.
_ALONE = re.compile(
    r"(?:(?:hey|hay)[\s,]*)?(?:arc|ark|arch|art|park|bark)[.,!?]*", re.IGNORECASE
)


def find_command(text: str) -> str | None:
    """The words after "Arc", "" if only "Arc" was said, or None without it.

    "Arc" has to start the speech or one of its sentences.
    """
    text = text.strip()
    if _ALONE.fullmatch(text):
        return ""
    match = _TRIGGER.search(text)
    return text[match.end():].strip() if match else None
