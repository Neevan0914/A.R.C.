"""The allowlist: how tools are described, checked, confirmed and run.

The AI can only name a tool and give arguments. Everything here is enforced in
code, so nothing the model writes can skip a check or a confirmation.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum

log = logging.getLogger(__name__)

CONFIRMATIONS = 3
CONFIRM_TIMEOUT = 60.0
RUN_TIMEOUT = 30.0


class ToolError(Exception):
    """An action could not be done. The message is shown to the user and the AI."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    run: Callable[..., str]  # returns what really happened, in plain words
    title: Callable[..., str]  # what is about to happen, for the history
    properties: dict = field(default_factory=dict)
    # Returns why an action needs confirmation, or None when it is safe.
    risk: Callable[..., str | None] = lambda **_: None
    for_ai: bool = True  # False: only the app itself uses it, so the AI never sees it

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": self.properties,
                    "required": list(self.properties),
                },
            },
        }

    def check(self, arguments: object) -> dict:
        """Return only the declared arguments, or raise ToolError."""
        if not isinstance(arguments, dict):
            raise ToolError("The AI sent arguments that could not be read.")
        checked = {}
        for name, rule in self.properties.items():
            value = arguments.get(name)
            if rule["type"] == "integer":
                if isinstance(value, float) and value.is_integer():
                    value = int(value)
                if isinstance(value, str) and value.strip().isdecimal():
                    value = int(value)
                valid = isinstance(value, int) and not isinstance(value, bool)
            else:
                value = value.strip() if isinstance(value, str) else value
                valid = isinstance(value, str) and 0 < len(value) <= 500
            if not valid or value not in rule.get("enum", [value]):
                raise ToolError(f"The AI gave a missing or invalid value for “{name}”.")
            checked[name] = value
        return checked


class ToolStatus(Enum):
    RUNNING = "Running"
    CONFIRMING = "Waiting for you"
    DONE = "Done"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


@dataclass(frozen=True)
class ToolEvent:
    id: int
    title: str
    status: ToolStatus
    detail: str = ""


@dataclass(frozen=True)
class ConfirmRequest:
    title: str
    reason: str
    step: int  # from 1 to CONFIRMATIONS


Confirm = Callable[[ConfirmRequest], Awaitable[bool]]
Notify = Callable[[ToolEvent], None]


class ToolBox:
    def __init__(self, tools: list[Tool]) -> None:
        self._tools = {tool.name: tool for tool in tools}
        self._ids = itertools.count(1)

    def new_id(self) -> int:
        """For an action that the history lists, but that isn't a tool."""
        return next(self._ids)

    def schemas(self) -> list[dict]:
        return [tool.schema() for tool in self._tools.values() if tool.for_ai]

    async def execute(
        self, name: str | Tool, arguments: object, confirm: Confirm, notify: Notify
    ) -> str:
        """Run one tool call. Always returns a truthful result for the AI.

        The AI only ever sends names. A Tool comes from A.R.C.'s own code.
        """
        event_id = self.new_id()
        title = "Unknown action"

        def report(status: ToolStatus, detail: str = "") -> None:
            notify(ToolEvent(event_id, title, status, detail))

        try:
            tool = name if isinstance(name, Tool) else self._tools.get(name)
            if tool is None:
                raise ToolError("A.R.C. has no such action.")
            title = tool.name.replace("_", " ").capitalize()
            checked = tool.check(arguments)
            title = tool.title(**checked)
            reason = tool.risk(**checked)
            if reason and not await self._confirmed(title, reason, confirm, report):
                report(ToolStatus.CANCELLED, "You did not confirm it.")
                return (
                    "NOT DONE. The user chose not to do this. Tell them it was not done. "
                    "Do not offer it again or ask whether to do it anyway."
                )
            report(ToolStatus.RUNNING)
            # Tools do blocking Windows calls, so they run off the event loop.
            result = await asyncio.wait_for(
                asyncio.to_thread(tool.run, **checked), RUN_TIMEOUT
            )
            report(ToolStatus.DONE, result.split("\n")[0])
            return result
        except asyncio.CancelledError:
            report(ToolStatus.CANCELLED, "Stopped.")
            raise
        except ToolError as exc:
            message = str(exc)
        except TimeoutError:
            message = "It took too long, and may still finish by itself."
        except Exception:
            log.exception("Tool %s failed", getattr(name, "name", name))
            message = "Something went wrong. Details are in arc.log."
        report(ToolStatus.FAILED, message)
        return f"FAILED. {message}"

    @staticmethod
    async def _confirmed(title: str, reason: str, confirm: Confirm, report) -> bool:
        report(ToolStatus.CONFIRMING)
        for step in range(1, CONFIRMATIONS + 1):
            try:
                request = ConfirmRequest(title, reason, step)
                if not await asyncio.wait_for(confirm(request), CONFIRM_TIMEOUT):
                    return False
            except TimeoutError:
                return False
        return True
