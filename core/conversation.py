"""In-session conversation memory."""

from __future__ import annotations

import json

Message = dict[str, object]


def estimate_tokens(text: str) -> int:
    """Rough, deliberately high estimate: about three characters per token."""
    return len(text) // 3 + 8


def _turn_tokens(turn: list[Message]) -> int:
    return sum(
        estimate_tokens(str(m["content"]))
        + (estimate_tokens(json.dumps(m["tool_calls"])) if "tool_calls" in m else 0)
        for m in turn
    )


class Conversation:
    """A list of turns. A turn is a question and everything that followed it.

    Whole turns are kept or dropped, so the model never sees a reply without its
    question, or the result of an action without the request for it.
    """

    def __init__(self) -> None:
        self._turns: list[list[Message]] = []

    def __len__(self) -> int:
        return len(self._turns)

    def add_turn(self, turn: list[Message]) -> None:
        self._turns.append(turn)

    def clear(self) -> None:
        self._turns.clear()

    def build_prompt(
        self, system: str, current: list[Message], token_budget: int
    ) -> list[Message]:
        """System prompt, as many recent turns as fit, and the current turn."""
        remaining = token_budget - estimate_tokens(system) - _turn_tokens(current)
        kept: list[list[Message]] = []
        for turn in reversed(self._turns):
            remaining -= _turn_tokens(turn)
            if remaining < 0:
                break
            kept.append(turn)
        history = [message for turn in reversed(kept) for message in turn]
        return [{"role": "system", "content": system}, *history, *current]
