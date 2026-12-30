"""Logging setup. Conversation text is never logged."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


def setup_logging(folder: Path) -> None:
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:  # None under pythonw.exe
        handlers.append(logging.StreamHandler())
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                folder / "arc.log", maxBytes=500_000, backupCount=1, encoding="utf-8"
            )
        )
    except OSError:
        pass  # Logging must never stop the app from starting.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers or [logging.NullHandler()],
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    sys.excepthook = lambda *exc: logging.getLogger("arc").error("Unhandled error", exc_info=exc)
