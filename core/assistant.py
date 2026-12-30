"""The A.R.C. brain: turns a user message into a streamed reply."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import datetime

from config.settings import Settings
from core.conversation import Conversation
from core.ollama_client import ChatChunk, OllamaClient, OllamaError


def system_prompt(settings: Settings, now: datetime) -> str:
    lines = [
        "You are A.R.C. (Apparently Really Clever), a personal desktop assistant "
        "running locally on the user's Windows 11 computer.",
        "Be warm, direct and concise, with an occasional touch of dry wit. "
        "Give longer answers only when the question needs them.",
        "Use the earlier conversation to understand follow-up requests.",
        "Right now you can only chat. You cannot open apps, control the computer, "
        "read files, browse the web or hear the user. If asked to do one of those "
        "things, say plainly that you can't do it yet. Never pretend you did.",
        f"The current local date and time is {now:%A, %B %d, %Y, %H:%M}.",
    ]
    if settings.user_name:
        lines.append(f"The user's name is {settings.user_name}.")
    return "\n".join(lines)


def pick_model(wanted: str, installed: list[str]) -> str | None:
    """Match the configured model to an installed one.

    Falls back to another tag of the same family (for example
    qwen3.5:4b-q4_K_M for qwen3.5:4b), and otherwise returns None.
    """
    if wanted in installed:
        return wanted
    if ":" not in wanted and f"{wanted}:latest" in installed:
        return f"{wanted}:latest"
    family = wanted.split(":")[0]
    relatives = [name for name in installed if name.split(":")[0] == family]
    closest = [name for name in relatives if name.startswith(wanted)]
    return (closest or relatives or [None])[0]


class Assistant:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.conversation = Conversation()
        self._client: OllamaClient | None = None

    async def _get_client(self) -> OllamaClient:
        if self._client and self._client.host != self.settings.host:
            await self.close()
        if self._client is None:
            self._client = OllamaClient(self.settings.host)
        return self._client

    async def close(self) -> None:
        client, self._client = self._client, None
        if client:
            await client.close()

    async def list_models(self) -> list[str]:
        return await (await self._get_client()).list_models()

    async def ask(self, text: str, model: str) -> AsyncIterator[ChatChunk]:
        """Stream the reply to `text`, and remember both sides.

        If the reply is stopped or fails part-way, what was said so far is
        remembered. If nothing was said, the question is forgotten, so that a
        retry does not ask it twice.
        """
        client = await self._get_client()
        settings = self.settings
        self.conversation.add("user", text)
        messages = self.conversation.build_prompt(
            system_prompt(settings, datetime.now()), settings.context_size * 3 // 4
        )
        options = {
            "num_ctx": settings.context_size,
            # Always bounded, so a model stuck in a loop cannot run forever.
            "num_predict": settings.context_size // (2 if settings.thinking else 4),
        }
        reply = ""
        try:
            think = settings.thinking
            while True:
                try:
                    stream = client.chat(model, messages, think=think, options=options)
                    async with aclosing(stream):
                        async for chunk in stream:
                            reply += chunk.content
                            yield chunk
                    break
                except OllamaError as exc:
                    if think and not reply and "does not support thinking" in str(exc):
                        think = False
                        continue
                    raise
        finally:
            if reply.strip():
                self.conversation.add("assistant", reply)
            else:
                self.conversation.drop_last()
