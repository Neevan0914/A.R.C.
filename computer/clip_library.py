"""The saved game clips: finds, renames and deletes them.

Instant Replay saves in the user's own video folder, next to videos that aren't clips.
Only files that are surely clips are listed, so nothing else can be renamed or deleted.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QFile

from computer.clips import clip_folders, find_videos
from core.game_mode import CALL
from core.tools import ToolError

log = logging.getLogger(__name__)
MAX_TITLE = 100
# What Instant Replay calls its files: "Hades II 2026.12.31 - 20.15.04.02.DVR.mp4". A
# recording that was started by hand has no "DVR".
_REPLAY = re.compile(r"\.dvr\.mp4$", re.IGNORECASE)
_STAMP = re.compile(r"\s*\d{4}\.\d\d\.\d\d - \d\d\.\d\d\.\d\d(?:\.\d+)?(?:\.dvr)?$", re.IGNORECASE)
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", re.IGNORECASE)
_CLIPS = r"(?:(?:saved |recorded |game |gaming )?clips|clips? gallery)"
_REQUEST = re.compile(
    CALL + r"(?:(?:please|can you|could you) )?"
    r"(?:(?:show|open|see|watch|view|let me (?:see|watch)|i want to (?:see|watch)|go to)"
    rf"(?: me)?(?: all)?(?: of)?(?: my| the)? {_CLIPS}"
    rf"|(?:where are |what are )?my {_CLIPS}|clips? gallery|(?:what|which) clips do i have)"
    r"(?:[\s,]+(?:please|for me|now))*[\s.!?]*",
    re.IGNORECASE,
)


class FileBusy(ToolError):
    """It may work a moment later."""


def is_gallery_request(text: str) -> bool:
    return _REQUEST.fullmatch(text.strip()) is not None


@dataclass(frozen=True)
class Clip:
    path: Path
    title: str
    game: str  # or "" when unknown
    saved: float
    size: int


def title_problem(title: str) -> str:
    """Why a file can't have this name, or ""."""
    if not title:
        return "Give the clip a name."
    if len(title) > MAX_TITLE:
        return f"That name is too long. Use at most {MAX_TITLE} characters."
    if found := re.search(r'[<>:"/\\|?*\x00-\x1f]', title):
        shown = found[0] if found[0].isprintable() else "that character"
        return f"Windows doesn't allow {shown} in a file name."
    if title.endswith("."):
        return "Windows doesn't allow a dot at the end of a file name."
    if _RESERVED.fullmatch(title):
        return "Windows keeps that name for itself. Pick another one."
    return ""


class ClipLibrary:
    """Remembers which files are clips, for those whose name doesn't tell."""

    def __init__(
        self, path: Path | None = None, folders: Callable[[], list[Path]] = clip_folders
    ) -> None:
        self._path, self._folders = path, folders
        self._lock = threading.RLock()  # clips are saved on another thread
        self._known: set[str] = set()
        self._load()

    def clips(self) -> list[Clip]:
        """All clips, newest first."""
        folders = self._folders()
        with self._lock:
            known = {Path(name) for name in self._known}
        replays = {video for video in find_videos(folders) if _REPLAY.search(video.name)}
        found: dict[str, Clip] = {}
        for path in replays | known:
            try:
                info = path.stat()
            except OSError:
                continue  # deleted or moved, or on a drive that isn't connected
            title = _STAMP.sub("", path.stem).strip() or path.stem
            game = "" if path.parent in folders else path.parent.name
            found[os.path.normcase(path)] = Clip(path, title, game, info.st_mtime, info.st_size)
        return sorted(found.values(), key=lambda clip: clip.saved, reverse=True)

    def add(self, path: Path) -> None:
        """Remember a clip that A.R.C. just saved. Not worth failing over."""
        with self._lock:
            self._known.add(str(path))
            self._save_quietly()

    def rename(self, clip: Clip, title: str) -> Path:
        title = re.sub(r"\.mp4$", "", title.strip(), flags=re.IGNORECASE).strip()
        if problem := title_problem(title):
            raise ToolError(problem)
        target = clip.path.with_name(f"{title}.mp4")
        if str(target) == str(clip.path):  # Windows paths are equal without the capitals
            return target
        with self._lock:
            try:
                if target.exists() and not target.samefile(clip.path):
                    raise ToolError("There is already a video with that name in this folder.")
            except OSError as exc:
                raise ToolError(f"The clip was not renamed: {exc.strerror}.") from exc
            before = set(self._known)
            # Remembered first: a renamed clip that isn't would disappear from the gallery.
            self._known.add(str(target))
            try:
                self._save()
                clip.path.rename(target)
            except OSError as exc:
                self._known = before
                self._save_quietly()
                raise _error(exc) from exc
            self._known.discard(str(clip.path))
            self._save_quietly()
        return target

    def delete(self, clip: Clip) -> None:
        """Move it to the Recycle Bin. Qt refuses when it would be gone for good."""
        file = QFile(str(clip.path))
        if not file.exists():
            raise ToolError("That clip isn't there anymore.")
        if not file.moveToTrash():
            log.error("A clip could not be deleted: %s", file.errorString())
            raise FileBusy(
                "The clip was not moved to the Recycle Bin. Another program may be using it, "
                "or its drive has no Recycle Bin."
            )
        with self._lock:
            self._known.discard(str(clip.path))
            self._save_quietly()

    def _save_quietly(self) -> None:
        try:
            self._save()
        except OSError as exc:
            log.error("The list of clips could not be saved: %s", exc)

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        draft = self._path.with_suffix(".tmp")
        draft.write_text(json.dumps(sorted(self._known), ensure_ascii=False, indent=1), "utf-8")
        os.replace(draft, self._path)

    def _load(self) -> None:
        if self._path is None:
            return
        try:
            names = json.loads(self._path.read_text("utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.error("The list of clips could not be read: %s", exc)
            return
        if isinstance(names, list):
            self._known = {
                name for name in names if isinstance(name, str) and name.lower().endswith(".mp4")
                and "\0" not in name and Path(name).is_absolute()
            }


def _error(exc: OSError) -> ToolError:
    if isinstance(exc, FileNotFoundError):
        return ToolError("That clip isn't there anymore.")
    if isinstance(exc, PermissionError):
        return FileBusy("The clip was not renamed. Another program may be using it.")
    return ToolError(f"The clip was not renamed: {exc.strerror}.")
