"""In-session conversation memory."""

from __future__ import annotations


def estimate_tokens(text: str) -> int:
    """Rough, deliberately high estimate: about three characters per token."""
    return len(text) // 3 + 8


class Conversation:
    def __init__(self) -> None:
        self._messages: list[dict[str, str]] = []

    def __len__(self) -> int:
        return len(self._messages)

    def add(self, role: str, content: str) -> None:
        self._messages.append({"role": role, "content": content})

    def drop_last(self) -> None:
        self._messages.pop()

    def clear(self) -> None:
        self._messages.clear()

    def build_prompt(self, system: str, token_budget: int) -> list[dict[str, str]]:
        """System prompt plus as many recent messages as fit in the budget.

        The newest message is always kept, and the kept history always starts
        with a user message so the model never sees a reply without its question.
        """
        remaining = token_budget - estimate_tokens(system)
        kept: list[dict[str, str]] = []
        for message in reversed(self._messages):
            remaining -= estimate_tokens(message["content"])
            if kept and remaining < 0:
                break
            kept.append(message)
        kept.reverse()
        while len(kept) > 1 and kept[0]["role"] != "user":
            kept.pop(0)
        return [{"role": "system", "content": system}, *kept]
