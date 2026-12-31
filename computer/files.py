"""Finding and opening files in the user's own folders."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from core.tools import ToolError

FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")
SKIPPED = {"node_modules", "__pycache__", "venv", "site-packages", "$recycle.bin"}
MAX_RESULTS = 15
MAX_SECONDS = 8.0
# Files that only show content. Anything else, such as a program or a script,
# needs confirmation because opening it can run code.
SAFE_TYPES = {
    ".txt", ".md", ".pdf", ".rtf", ".csv", ".log", ".docx", ".xlsx", ".pptx", ".odt",
    ".ods", ".odp", ".epub", ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic",
    ".tif", ".tiff", ".mp3", ".wav", ".flac", ".m4a", ".ogg", ".mp4", ".mkv", ".mov",
    ".avi", ".webm",
}


def user_folders(home: Path | None = None) -> list[Path]:
    home = home or Path.home()
    # OneDrive often moves Desktop, Documents and Pictures into its own folder.
    candidates = [base / name for base in (home, home / "OneDrive") for name in FOLDERS]
    return [folder for folder in candidates if folder.is_dir()]


def _open(path: Path) -> None:
    os.startfile(path)


def _reveal(path: Path) -> None:
    # explorer.exe needs this exact quoting. Windows paths cannot contain quotes.
    subprocess.Popen(f'explorer.exe /select,"{path}"')


class FileFinder:
    """Files are opened by their number in the last search, never by a path.

    So the AI can only open something that a search really found.
    """

    def __init__(self, folders: list[Path] | None = None, open_=_open, reveal=_reveal) -> None:
        self._folders = user_folders() if folders is None else folders
        self._open, self._reveal = open_, reveal
        self._results: list[Path] = []

    def search(self, query: str) -> str:
        words = query.casefold().split()
        deadline = time.monotonic() + MAX_SECONDS
        found: list[tuple[float, Path]] = []
        complete = True
        for folder in self._folders:
            for root, folders, files in os.walk(folder):
                if time.monotonic() > deadline:
                    complete = False
                    break
                folders[:] = [
                    d for d in folders if d.casefold() not in SKIPPED and not d.startswith(".")
                ]
                for name in files:
                    if all(word in name.casefold() for word in words):
                        path = Path(root, name)
                        try:
                            found.append((path.stat().st_mtime, path))
                        except OSError:
                            continue
        found.sort(reverse=True)
        self._results = [path for _, path in found[:MAX_RESULTS]]

        note = "" if complete else " The search ran out of time, so there may be more."
        if not found:
            return f"No files matching “{query}” were found in your folders.{note}"
        plural = "file" if len(found) == 1 else "files"
        lines = [f"Found {len(found)} {plural} matching “{query}”.{note}"]
        if len(found) > MAX_RESULTS:
            lines.append(f"The newest {MAX_RESULTS} are listed.")
        lines += [
            f"{number}. {path.name} (in {path.parent})"
            for number, path in enumerate(self._results, 1)
        ]
        return "\n".join(lines)

    def _get(self, number: int) -> Path:
        if not 1 <= number <= len(self._results):
            raise ToolError("That file is not in the latest search results. Search first.")
        path = self._results[number - 1]
        if not path.is_file():
            raise ToolError(f"{path.name} is no longer there.")
        return path

    def title(self, number: int, action: str) -> str:
        name = self._get(number).name
        return f"Open {name}" if action == "open" else f"Show {name} in its folder"

    def risk(self, number: int, action: str) -> str | None:
        path = self._get(number)
        if action == "open" and path.suffix.casefold() not in SAFE_TYPES:
            return f"Opening a {path.suffix or 'file with no type'} file could run a program."
        return None

    def open(self, number: int, action: str) -> str:
        path = self._get(number)
        try:
            if action == "open":
                self._open(path)
                return f"Asked Windows to open {path.name}."
            self._reveal(path)
            return f"Showed {path.name} in File Explorer."
        except OSError as exc:
            raise ToolError(f"Windows could not open {path.name}.") from exc
