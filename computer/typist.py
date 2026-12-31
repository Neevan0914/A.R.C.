"""Types text into the window that is being used."""

from __future__ import annotations

import re
import time
from collections import deque

from computer.apps import find_best
from computer.windows_api import Window, WindowsDesktop
from core.tools import ToolError

SWITCH_SECONDS = 1.5
SETTLE_SECONDS = 0.15  # for the app to put the cursor back where it was


def app_name(window: Window) -> str:
    """The app in a title such as "Essay.docx - Word"."""
    return re.split(r"\s[-–—|]\s", window.title)[-1].strip() or window.title


class Typist:
    def __init__(self, desktop: WindowsDesktop) -> None:
        self._desktop = desktop
        self._used: deque[Window] = deque(maxlen=8)  # the latest is last

    def notice(self) -> None:
        """Remember which window is in use, to go back to it from A.R.C.'s own window."""
        window = self._desktop.front_window()
        if window and (not self._used or self._used[-1].handle != window.handle):
            self._used.append(window)

    def front(self) -> Window | None:
        return self._desktop.front_window()

    def aim(self, app: str = "") -> Window | None:
        """The window to type into, brought to the front. That is `app` if it was named,
        or else the one in use. When that is A.R.C., it is the one used before it."""
        if app:
            windows = self._desktop.windows()
            title = find_best(app, list({w.title for w in windows}))
            return self._switch(next(w for w in windows if w.title == title))
        if front := self.front():
            return front
        for window in reversed(list(self._used)):
            if self._desktop.on_screen(window):
                return self._switch(window)
        return None

    def _switch(self, window: Window) -> Window:
        self._desktop.focus(window)
        deadline = time.monotonic() + SWITCH_SECONDS
        while not self._in_front(window):
            if time.monotonic() > deadline:
                raise ToolError(f"Windows did not switch to {app_name(window)}.")
            time.sleep(0.02)
        time.sleep(SETTLE_SECONDS)
        return window

    def _in_front(self, window: Window) -> bool:
        front = self.front()
        return front is not None and front.handle == window.handle

    def type(self, window: Window, text: str) -> None:
        """Only types while that window is still in front."""
        def check() -> None:
            if not self._in_front(window):
                raise ToolError(f"I stopped typing, because {app_name(window)} is no longer in front.")

        check()
        self._desktop.type_text(window, text, check)
