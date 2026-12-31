"""Small async client for the local Ollama HTTP API."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx


class OllamaError(Exception):
    """An Ollama problem, with a message that can be shown to the user."""


class OllamaUnavailable(OllamaError):
    """Ollama is not running or cannot be reached."""


class ModelNotFound(OllamaError):
    """The requested model is not installed."""


@dataclass(frozen=True)
class ChatChunk:
    content: str = ""
    thinking: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    done: bool = False
    done_reason: str = ""
    tokens: int = 0
    seconds: float = 0.0


class OllamaClient:
    def __init__(self, host: str) -> None:
        self.host = host
        # trust_env=False: a system proxy must not intercept local traffic.
        # The long read timeout covers loading a model from disk.
        self._http = httpx.AsyncClient(
            base_url=host,
            timeout=httpx.Timeout(10.0, connect=3.0, read=180.0),
            trust_env=False,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def list_models(self) -> list[str]:
        """Names of the installed models."""
        try:
            response = await self._http.get("/api/tags", timeout=5.0)
            response.raise_for_status()
            models = response.json().get("models") or []
            return sorted(m["name"] for m in models)
        except httpx.HTTPStatusError as exc:
            raise OllamaError(
                f"Ollama returned an error (HTTP {exc.response.status_code})."
            ) from exc
        except httpx.HTTPError as exc:
            raise self._unavailable() from exc
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise OllamaError(f"The server at {self.host} is not Ollama.") from exc

    async def about(self, model: str) -> dict:
        """What Ollama knows about a model, such as whether it can see pictures."""
        try:
            response = await self._http.post("/api/show", json={"model": model})
            if response.status_code != 200:
                raise self._error_from(model, response.status_code, response.content)
            about = response.json()
        except httpx.HTTPError as exc:
            raise self._unavailable() from exc
        except ValueError as exc:
            raise OllamaError("Ollama sent a reply that could not be read.") from exc
        return about if isinstance(about, dict) else {}

    async def unload(self, model: str, seconds: float = 8.0) -> int | None:
        """Free the memory the model uses now, instead of after ten minutes.

        Waits until Ollama confirms it. Returns the size in bytes, or None if the model
        wasn't loaded.
        """
        try:
            size = (await self._loaded()).get(model)
            if size is None:
                return None
            response = await self._http.post(
                "/api/generate", json={"model": model, "keep_alive": 0}
            )
            response.raise_for_status()
            deadline = time.monotonic() + seconds
            while model in await self._loaded():
                if time.monotonic() > deadline:
                    raise OllamaError("Ollama has not unloaded the AI yet.")
                await asyncio.sleep(0.1)
            return size
        except httpx.HTTPStatusError as exc:
            raise OllamaError("Ollama could not unload the AI.") from exc
        except httpx.HTTPError as exc:
            raise self._unavailable() from exc
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise OllamaError("Ollama sent a reply that could not be read.") from exc

    async def _loaded(self) -> dict[str, int]:
        """The models in memory, with their size in bytes."""
        response = await self._http.get("/api/ps")
        response.raise_for_status()
        models = response.json().get("models") or []
        return {m["name"]: m.get("size") or 0 for m in models}

    async def chat(
        self,
        model: str,
        messages: list[dict],
        *,
        think: bool,
        options: dict,
        tools: list[dict] | None = None,
        keep_alive: str = "10m",
    ) -> AsyncIterator[ChatChunk]:
        """Stream a reply. Closing the iterator makes Ollama stop generating."""
        body = {
            "model": model,
            "messages": messages,
            "stream": True,
            "think": think,
            "options": options,
            "keep_alive": keep_alive,
        }
        if tools:
            body["tools"] = tools
        try:
            async with self._http.stream("POST", "/api/chat", json=body) as response:
                if response.status_code != 200:
                    raise self._error_from(model, response.status_code, await response.aread())
                finished = False
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = self._parse(line)
                    yield chunk
                    finished = finished or chunk.done
                if not finished:
                    raise OllamaError("Ollama stopped before it finished the reply.")
        except httpx.ReadTimeout as exc:
            raise OllamaError("Ollama took too long to respond.") from exc
        except httpx.ConnectError as exc:
            raise self._unavailable() from exc
        except httpx.ConnectTimeout as exc:
            raise self._unavailable() from exc
        except httpx.HTTPError as exc:
            raise OllamaError("The connection to Ollama was lost.") from exc

    @staticmethod
    def _parse(line: str) -> ChatChunk:
        try:
            data = json.loads(line)
            if data.get("error"):
                raise OllamaError(f"Ollama reported an error: {data['error']}")
            message = data.get("message") or {}
            return ChatChunk(
                content=message.get("content") or "",
                thinking=message.get("thinking") or "",
                tool_calls=message.get("tool_calls") or [],
                done=bool(data.get("done")),
                done_reason=data.get("done_reason") or "",
                tokens=data.get("eval_count") or 0,
                seconds=(data.get("eval_duration") or 0) / 1e9,
            )
        except (ValueError, AttributeError, TypeError) as exc:
            raise OllamaError("Ollama sent a reply that could not be read.") from exc

    @staticmethod
    def _error_from(model: str, status: int, body: bytes) -> OllamaError:
        try:
            detail = str(json.loads(body)["error"])
        except (ValueError, KeyError, TypeError):
            detail = f"HTTP {status}"
        if status == 404 and "not found" in detail.lower():
            return ModelNotFound(
                f"The model {model} is not installed. Choose another one in Settings, "
                f"or run: ollama pull {model}"
            )
        return OllamaError(f"Ollama reported an error: {detail}")

    def _unavailable(self) -> OllamaUnavailable:
        return OllamaUnavailable(
            f"Can't reach Ollama at {self.host}. Start the Ollama app and try again."
        )
