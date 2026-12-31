"""How sarcastic A.R.C. is, for the remarks that are written in the code.

There is one A.R.C. with one tone, and remarks are made all over it, so the level is kept
here instead of being passed through everything. The window sets it from the settings.
What the AI says follows the same setting, in core/assistant.py.
"""

from __future__ import annotations

import random

from config.settings import DEFAULT_SARCASM

# Remarks for each of SARCASM_LEVELS, from perfect butler to merciless.
Lines = tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]

_level = DEFAULT_SARCASM


def set_level(level: int) -> None:
    global _level
    _level = level


def at_level(lines: Lines) -> tuple[str, ...]:
    return lines[_level]


def pick(lines: Lines) -> str:
    """One of the remarks for this level. It can be "" where some say nothing."""
    return random.choice(at_level(lines))
