"""Turns streamed Markdown into sentences that sound right when spoken."""

from __future__ import annotations

import re

_FENCE = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_END = re.compile(r"(?<=[.!?:])[\"”’)*_]*\s+|\n+")
_SHORT = {"mr.", "mrs.", "ms.", "dr.", "e.g.", "i.e.", "vs.", "st.", "approx.", "a.r.c."}
MIN_LENGTH = 12


def clean(text: str) -> str:
    """Remove Markdown marks and symbols that should not be read aloud."""
    text = re.sub(r"\\([\\`*_~<\[])", r"\1", text)  # shown as they are, not as Markdown
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://(?:www\.)?([^\s/]+)\S*", r"\1", text)
    text = re.sub(r"^\s*(?:#{1,6}|>|[-*+]|\d+\.)\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\|?[\s:|-]+\|?\s*$", "", text, flags=re.MULTILINE)
    text = text.replace("|", ", ").replace("A.R.C.", "Arc")
    text = re.sub(r"[*_`~#]+", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    return re.sub(r"\s+", " ", text).strip(" ,")


class SentenceStream:
    """Feed it text as it arrives. It returns sentences once they are complete."""

    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, text: str) -> list[str]:
        self._buffer += text
        if self._buffer.count("```") % 2:
            # Wait for the code block to end, but speak what came before it.
            before, fence, code = self._buffer.rpartition("```")
            self._buffer = before
            ready = self._take(final=True)
            self._buffer = fence + code
            return ready
        return self._take(final=False)

    def finish(self) -> list[str]:
        return self._take(final=True)

    def _take(self, final: bool) -> list[str]:
        text = _FENCE.sub("\nThe code is in the chat.\n", self._buffer)
        sentences, start = [], 0
        for match in _END.finditer(text):
            piece = text[start:match.start()]
            words = piece.split()
            ends_line = "\n" in match.group()
            if not ends_line and (
                len(piece) < MIN_LENGTH or (words and words[-1].casefold() in _SHORT)
            ):
                continue
            sentences.append(piece)
            start = match.end()
        self._buffer = text[start:]
        if final:
            sentences.append(self._buffer)
            self._buffer = ""
        return [s for s in map(clean, sentences) if re.search(r"\w", s)]
