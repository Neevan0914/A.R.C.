"""User settings, stored as JSON in the user's application-data folder."""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

DEFAULT_MODEL = "qwen3.5:4b"
DEFAULT_HOST = "http://127.0.0.1:11434"
CONTEXT_SIZES = (4096, 8192, 16384, 32768)
MAX_ROUTINES = 50
SARCASM_LEVELS = ("Perfect butler", "Dry wit", "Sarcastic", "Merciless")
DEFAULT_SARCASM = 1
PLAYTIME_CHOICES = ("open", "always", "off")  # "open": while A.R.C. is running anyway
SPEAK_CHOICES = ("voice", "always", "never")  # "voice": when spoken to


def app_data_dir() -> Path:
    """Folder for settings and logs. ARC_DATA_DIR overrides it."""
    override = os.environ.get("ARC_DATA_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "ARC"


def normalize_host(value: str) -> str:
    """Return a clean http(s) base URL, or raise ValueError."""
    text = value.strip()
    if not text:
        raise ValueError("Enter the Ollama address.")
    if "://" not in text:
        text = "http://" + text
    parts = urlsplit(text)
    try:
        port = parts.port
    except ValueError:
        raise ValueError("The port in the Ollama address is not valid.") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("The Ollama address must look like http://127.0.0.1:11434.")
    if parts.path.strip("/") or parts.query or parts.fragment or parts.username:
        raise ValueError("The Ollama address should only have a host and a port.")
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{parts.scheme}://{host}:{port or 11434}"


def _names(value: object, longest: int = 200) -> list[str]:
    """The usable texts of an untrusted list, each once."""
    items = value[:50] if isinstance(value, list) else []
    texts = [i.strip() for i in items if isinstance(i, str) and 0 < len(i.strip()) <= longest]
    return list(dict.fromkeys(texts))


def _programs(value: object) -> list[str]:
    return [
        name.casefold() for name in _names(value)
        if re.fullmatch(r"[^\\/:*?\"<>|]{1,100}\.exe", name, re.I)
    ]


@dataclass
class Routine:
    """Something the user named, such as "Homework mode", and what it does."""

    name: str
    apps: list[str] = field(default_factory=list)  # names from the Start menu, Steam or Epic
    sites: list[str] = field(default_factory=list)
    music: str = ""  # the app that plays it
    close: list[str] = field(default_factory=list)  # programs such as chrome.exe

    @classmethod
    def from_dict(cls, data: object) -> "Routine | None":
        if not isinstance(data, dict) or not (name := _names([data.get("name")], 40)):
            return None
        return cls(
            name[0], _names(data.get("apps")), _names(data.get("sites"), 500),
            "".join(_names([data.get("music")])), _programs(data.get("close")),
        )


@dataclass
class Settings:
    model: str = DEFAULT_MODEL
    host: str = DEFAULT_HOST
    user_name: str = ""
    place: str = ""  # the town for the weather, or "" for no weather
    context_size: int = 8192
    thinking: bool = False
    always_listen: bool = False
    speak_replies: str = "voice"
    sarcasm: int = DEFAULT_SARCASM  # an index of SARCASM_LEVELS
    clip_when_closed: bool = False
    count_playtime: str = "open"
    game: str = ""  # the name of the game that game mode opens
    game_close: list[str] = field(default_factory=list)  # programs such as chrome.exe
    routines: list[Routine] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: object) -> "Settings":
        """Build settings from untrusted JSON, using defaults for bad values."""
        settings = cls()
        if not isinstance(data, dict):
            return settings
        if isinstance(data.get("model"), str) and data["model"].strip():
            settings.model = data["model"].strip()
        if isinstance(data.get("host"), str):
            try:
                settings.host = normalize_host(data["host"])
            except ValueError:
                log.warning("Ignoring an invalid Ollama address in the settings file")
        if isinstance(data.get("user_name"), str):
            settings.user_name = data["user_name"].strip()[:60]
        if isinstance(data.get("place"), str):
            settings.place = data["place"].strip()[:100]
        if data.get("context_size") in CONTEXT_SIZES:
            settings.context_size = data["context_size"]
        for name in ("thinking", "always_listen", "clip_when_closed"):
            if isinstance(data.get(name), bool):
                setattr(settings, name, data[name])
        if data.get("speak_replies") in SPEAK_CHOICES:
            settings.speak_replies = data["speak_replies"]
        if data.get("count_playtime") in PLAYTIME_CHOICES:
            settings.count_playtime = data["count_playtime"]
        if type(data.get("sarcasm")) is int and 0 <= data["sarcasm"] < len(SARCASM_LEVELS):
            settings.sarcasm = data["sarcasm"]
        if isinstance(data.get("game"), str):
            settings.game = data["game"].strip()[:200]
        settings.game_close = _programs(data.get("game_close"))
        if isinstance(data.get("routines"), list):
            found = (Routine.from_dict(item) for item in data["routines"][:MAX_ROUTINES])
            settings.routines = [routine for routine in found if routine]
        return settings


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or app_data_dir() / "settings.json"

    def load(self) -> Settings:
        try:
            return Settings.from_dict(json.loads(self.path.read_text("utf-8")))
        except FileNotFoundError:
            return Settings()
        except (OSError, ValueError) as exc:
            log.warning("Could not read settings, using defaults: %s", exc)
            return Settings()

    def save(self, settings: Settings) -> None:
        """Write atomically so a crash cannot leave a half-written file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(asdict(settings), indent=2), "utf-8")
        os.replace(temp, self.path)
