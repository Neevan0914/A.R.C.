"""Opening websites and searches in the user's default browser."""

from __future__ import annotations

import webbrowser
from urllib.parse import quote_plus, urlsplit

from core.tools import ToolError


def clean_url(text: str) -> str:
    """Return a safe http(s) address, or raise ToolError."""
    url = text if "://" in text else "https://" + text
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        parts.port  # noqa: B018 - raises ValueError when the port is invalid
    except ValueError:
        host = ""
    if (
        not host
        or parts.scheme not in ("http", "https")
        or parts.username is not None
        or ("." not in host and host != "localhost")
        or any(c.isspace() or c in '"<>\\^`{|}' or ord(c) < 32 for c in url)
    ):
        raise ToolError(f"“{text}” is not a website address that A.R.C. can open.")
    return url


def open_website(url: str) -> str:
    address = clean_url(url)
    if not webbrowser.open(address):
        raise ToolError("Your browser could not be opened.")
    return f"Opened {address} in your browser."


def web_search(query: str) -> str:
    if not webbrowser.open("https://www.google.com/search?q=" + quote_plus(query)):
        raise ToolError("Your browser could not be opened.")
    return f"Opened a web search for “{query}”. The results are in the browser; you can't see them."
