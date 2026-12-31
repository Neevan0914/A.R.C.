"""Saves game clips by asking NVIDIA Instant Replay to keep the last seconds.

Instant Replay already records on the graphics card's own video encoder, together
with the game's sound. A second recorder in A.R.C. would only cost memory and speed.
"""

from __future__ import annotations

import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

from core.tools import ToolError

WAIT_SECONDS = 15.0
_REQUEST = re.compile(
    r"(?:(?:please|can you|could you)\s+)?"
    r"(?:clip(?:ped)?(?:\s+(?:that|this|it))?"
    r"|(?:save|make|take)\s+(?:a|the|that|this)\s+clip"
    r"|(?:clip|save|record)\s+(?:that\s+|the\s+)?last\s+(?:[\w-]+\s+){1,2}seconds)"
    r"(?:[\s,]+(?:please|for me|now))*[\s.!?]*",
    re.IGNORECASE,
)


def is_clip_request(text: str) -> bool:
    """Recognised without the AI, so that it is quick and doesn't load the model."""
    return _REQUEST.fullmatch(text.strip()) is not None


def clip_folders() -> list[Path]:
    """Where Instant Replay may save: the folder set in NVIDIA's app, then Videos."""
    folders = [Path.home() / "Videos"]
    if sys.platform == "win32":
        import winreg

        def read(key: str, name: str):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                    return winreg.QueryValueEx(handle, name)[0]
            except OSError:
                return None

        shell = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        videos = read(shell, "My Video")
        if isinstance(videos, str):
            folders.insert(0, Path(os.path.expandvars(videos)))
        chosen = read(
            r"Software\NVIDIA Corporation\Global\ShadowPlay\NVSPCAPS", "DefaultPathW"
        )
        if isinstance(chosen, bytes):
            chosen = chosen.decode("utf-16-le", "ignore").split("\0")[0]
        if isinstance(chosen, str) and chosen:
            folders.insert(0, Path(chosen))
    return list(dict.fromkeys(folder for folder in folders if folder.is_dir()))


def find_videos(folders: list[Path]) -> set[Path]:
    found: set[Path] = set()
    for folder in folders:
        for pattern in ("*.mp4", "*/*.mp4"):  # each game gets its own folder
            try:
                found.update(folder.glob(pattern))
            except OSError:
                continue
    return found


class ClipSaver:
    def __init__(
        self, press: Callable[[], None],
        folders: Callable[[], list[Path]] = clip_folders,
        wait_seconds: float = WAIT_SECONDS,
        keep: Callable[[Path], None] = lambda path: None,
    ) -> None:
        """`keep` is told about each new clip."""
        self._press, self._folders, self._wait = press, folders, wait_seconds
        self._keep = keep

    def save(self) -> str:
        """Only reports a clip once its file is really there."""
        folders = self._folders()
        before = find_videos(folders)
        self._press()
        deadline = time.monotonic() + self._wait
        while time.monotonic() < deadline:
            time.sleep(0.25)
            new = find_videos(folders) - before
            if new:
                clip = new.pop()
                self._keep(clip)
                return f"Saved {clip.name} in {clip.parent}."
        raise ToolError(
            "No new clip appeared. Press Alt+Z and check that Instant Replay is on, "
            "and that its save shortcut is Alt+F10."
        )
