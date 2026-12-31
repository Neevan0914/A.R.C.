"""Downloads the speech models once, and checks every file."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import httpx

from config.settings import app_data_dir

MANIFEST = Path(__file__).with_name("models.json")


class ModelError(Exception):
    """A download problem, with a message that can be shown to the user."""


@dataclass(frozen=True)
class ModelFile:
    path: str  # where it goes, relative to the models folder
    url: str
    size: int
    sha256: str


def models_dir() -> Path:
    # Models are large, so they don't belong in the roaming profile.
    local = os.environ.get("LOCALAPPDATA")
    if sys.platform == "win32" and local and "ARC_DATA_DIR" not in os.environ:
        return Path(local) / "ARC" / "models"
    return app_data_dir() / "models"


def load_manifest(path: Path = MANIFEST) -> list[ModelFile]:
    files = [ModelFile(**row) for row in json.loads(path.read_text("utf-8"))["files"]]
    for file in files:
        parts = PurePosixPath(file.path)
        if parts.is_absolute() or ".." in parts.parts or not file.url.startswith("https://"):
            raise ValueError(f"Unsafe manifest entry: {file.path}")
    return files


class ModelStore:
    def __init__(
        self, folder: Path | None = None, files: list[ModelFile] | None = None,
        client: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self.folder = folder or models_dir()
        self.files = load_manifest() if files is None else files
        self._client = client or (
            lambda: httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(30))
        )

    def missing(self) -> list[ModelFile]:
        """Files are only put in place after their checksum matched, so size is enough."""
        def present(file: ModelFile) -> bool:
            try:
                return (self.folder / file.path).stat().st_size == file.size
            except OSError:
                return False

        return [file for file in self.files if not present(file)]

    async def download(self, progress: Callable[[int, int], None]) -> None:
        """Fetch what is missing. Safe to cancel, and to run again afterwards."""
        missing = self.missing()
        total, done = sum(f.size for f in missing), 0
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(self.folder).free < total + 200_000_000:
                raise ModelError(
                    f"There isn't enough free disk space. {total / 1e6:.0f} MB is needed."
                )
            progress(0, total)
            limit = asyncio.Semaphore(6)

            async def fetch(client: httpx.AsyncClient, file: ModelFile) -> None:
                nonlocal done
                async with limit:
                    async for count in self._fetch(client, file):
                        done += count
                        progress(done, total)

            async with self._client() as client, asyncio.TaskGroup() as group:
                for file in missing:
                    group.create_task(fetch(client, file))
        except* ModelError as errors:
            raise errors.exceptions[0] from None
        except* httpx.HTTPError as errors:
            raise ModelError(
                "The download failed. Check your internet connection and try again."
            ) from errors
        except* OSError as errors:
            raise ModelError("The speech models could not be saved to disk.") from errors

    async def _fetch(self, client: httpx.AsyncClient, file: ModelFile):
        target = self.folder / file.path
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        digest = hashlib.sha256()
        try:
            async with client.stream("GET", file.url) as response:
                response.raise_for_status()
                with part.open("wb") as out:
                    async for chunk in response.aiter_bytes(1 << 18):
                        out.write(chunk)
                        digest.update(chunk)
                        yield len(chunk)
            if digest.hexdigest() != file.sha256:
                raise ModelError(f"{target.name} was damaged in the download. Try again.")
            os.replace(part, target)
        finally:
            part.unlink(missing_ok=True)
