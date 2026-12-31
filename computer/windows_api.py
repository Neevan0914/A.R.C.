"""Window and media-key control through the Windows API."""

from __future__ import annotations

import ctypes
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

import psutil

from core.tools import ToolError

MEDIA_KEYS = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
    "mute": 0xAD,
    "volume_down": 0xAE,
    "volume_up": 0xAF,
}
_SHOW = {"minimize": 6, "maximize": 3, "restore": 9}
_WM_CLOSE = 0x0010
_KEY_EXTENDED, _KEY_UP = 1, 2
_VK_MENU, _VK_F10 = 0x12, 0x79
_KEY_UNICODE = 4
_MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt and Windows
_CHUNK = 200  # characters that are typed at once
_SHORTCUT_BREAKERS = (0xA0, 0xA1, 0xA2, 0xA3, 0x5B, 0x5C)  # Shift, Ctrl and Windows


@dataclass(frozen=True)
class Window:
    handle: int
    title: str
    process: int = 0


if sys.platform == "win32":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi")
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    class _MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    class _KeyInput(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _MouseInput(ctypes.Structure):  # unused, but it sets the size of _Input
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _InputUnion(ctypes.Union):
        _fields_ = [("ki", _KeyInput), ("mi", _MouseInput)]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]

    _user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
    _user32.SendInput.restype = wintypes.UINT
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    # Handles are 64-bit, so every signature is declared.
    _user32.EnumWindows.argtypes = [_EnumProc, wintypes.LPARAM]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD),
    ]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, *([ctypes.c_int] * 4), wintypes.UINT,
    ]
    _user32.keybd_event.argtypes = [
        wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t,
    ]
    _user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ]


class WindowsDesktop:
    """The real desktop. Tests replace it with a stand-in."""

    def windows(self) -> list[Window]:
        """Open windows of other programs, front to back."""
        found: list[Window] = []

        def visit(handle, _):
            length = _user32.GetWindowTextLengthW(handle)
            if length and _user32.IsWindowVisible(handle) and not self._cloaked(handle):
                process = wintypes.DWORD()
                _user32.GetWindowThreadProcessId(handle, ctypes.byref(process))
                buffer = ctypes.create_unicode_buffer(length + 1)
                _user32.GetWindowTextW(handle, buffer, length + 1)
                if process.value != os.getpid() and buffer.value != "Program Manager":
                    found.append(Window(handle, buffer.value, process.value))
            return True

        _user32.EnumWindows(_EnumProc(visit), 0)
        return found

    @staticmethod
    def program(window: Window) -> str:
        """The program that owns the window, such as chrome.exe, or "" if unknown."""
        try:
            return psutil.Process(window.process).name().casefold()
        except psutil.Error:
            return ""

    @staticmethod
    def running(programs: list[str]) -> set[str]:
        """Which of these programs are running, also without a window."""
        names = {(p.info["name"] or "").casefold() for p in psutil.process_iter(["name"])}
        return names & set(programs)

    @staticmethod
    def process_in_front() -> int:
        """The process of the window that is being used, or 0."""
        process = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(
            _user32.GetForegroundWindow(), ctypes.byref(process)
        )
        return process.value

    @staticmethod
    def in_front() -> tuple[str, str]:
        """The program file and the title of the window that is being used, or "" and "".

        Cheap enough to ask every few seconds during a game. A.R.C.'s own window counts
        as none, because reading its title from another thread could make both wait.
        """
        handle, process = _user32.GetForegroundWindow(), wintypes.DWORD()
        _user32.GetWindowThreadProcessId(handle, ctypes.byref(process))
        if not process.value or process.value == os.getpid():
            return "", ""
        try:
            path = psutil.Process(process.value).exe()
        except (psutil.Error, OSError):
            return "", ""
        buffer = ctypes.create_unicode_buffer(200)
        _user32.GetWindowTextW(handle, buffer, 200)
        return path, buffer.value

    @staticmethod
    def front_window() -> Window | None:
        """The window that is being used, or None for A.R.C., the desktop and the taskbar.

        As in in_front(), A.R.C.'s own title is never read.
        """
        handle, process = _user32.GetForegroundWindow(), wintypes.DWORD()
        _user32.GetWindowThreadProcessId(handle, ctypes.byref(process))
        if not process.value or process.value == os.getpid():
            return None
        buffer = ctypes.create_unicode_buffer(300)
        _user32.GetWindowTextW(handle, buffer, 300)
        if buffer.value in ("", "Program Manager"):
            return None
        return Window(handle, buffer.value, process.value)

    def on_screen(self, window: Window) -> bool:
        """Whether it is still open, and not minimized."""
        return bool(
            _user32.IsWindow(window.handle) and _user32.IsWindowVisible(window.handle)
            and not _user32.IsIconic(window.handle) and not self._cloaked(window.handle)
        )

    def type_text(self, window: Window, text: str, check: Callable[[], None]) -> None:
        """Type into the window in front, as if on a keyboard. `check` runs before each
        part, and raises when it should not go on."""
        # Windows drops keys for a program with more rights without saying so. Such a
        # program doesn't let this one look at it either.
        access = _kernel32.OpenProcess(0x0400, False, window.process)
        if not access:
            raise ToolError(
                "Windows doesn't let me type into that app, because it is protected or runs "
                "as administrator."
            )
        _kernel32.CloseHandle(access)
        # With Ctrl or Alt held down, letters would be shortcuts.
        deadline = time.monotonic() + 2
        while any(_user32.GetAsyncKeyState(key) & 0x8000 for key in _MODIFIERS):
            if time.monotonic() > deadline:
                raise ToolError("I didn't type, because Shift, Ctrl, Alt or Windows is held down.")
            time.sleep(0.02)
        for start in range(0, len(text), _CHUNK):
            check()
            units = text[start:start + _CHUNK].encode("utf-16-le")
            codes = [int.from_bytes(units[i:i + 2], "little") for i in range(0, len(units), 2)]
            keys = (_Input * (2 * len(codes)))()
            for index, key in enumerate(keys):
                key.type = 1  # keyboard
                key.u.ki.wScan = codes[index // 2]
                key.u.ki.dwFlags = _KEY_UNICODE | (_KEY_UP if index % 2 else 0)
            if _user32.SendInput(len(keys), keys, ctypes.sizeof(_Input)) != len(keys):
                raise ToolError("Windows did not accept all of the typing.")
            time.sleep(0.01)

    @staticmethod
    def _cloaked(handle) -> bool:
        """Suspended Store apps keep invisible windows that report as visible."""
        value = wintypes.DWORD()
        _dwmapi.DwmGetWindowAttribute(handle, 14, ctypes.byref(value), ctypes.sizeof(value))
        return bool(value.value)

    def focus(self, window: Window) -> None:
        self._check(window)
        if _user32.IsIconic(window.handle):
            _user32.ShowWindow(window.handle, _SHOW["restore"])
        if not _user32.SetForegroundWindow(window.handle):
            # Windows only lets the program with the latest key press change focus.
            _user32.keybd_event(_VK_MENU, 0, 0, 0)
            _user32.keybd_event(_VK_MENU, 0, _KEY_UP, 0)
            if not _user32.SetForegroundWindow(window.handle):
                raise ToolError(f"Windows did not allow switching to {window.title}.")

    def show(self, window: Window, how: str) -> None:
        self._check(window)
        _user32.ShowWindow(window.handle, _SHOW[how])

    def snap(self, window: Window, side: str) -> None:
        self._check(window)
        info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
        monitor = _user32.MonitorFromWindow(window.handle, 2)
        if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            raise ToolError("Windows did not report the screen size.")
        area = info.rcWork
        half = (area.right - area.left) // 2
        left = area.left if side == "left" else area.left + half
        _user32.ShowWindow(window.handle, _SHOW["restore"])
        no_z_order = 0x0004
        if not _user32.SetWindowPos(
            window.handle, None, left, area.top, half, area.bottom - area.top, no_z_order
        ):
            raise ToolError(f"Windows did not allow moving {window.title}.")

    def close(self, window: Window) -> None:
        """Ask the window to close, as its X button does, so it can offer to save."""
        self._check(window)
        if not _user32.PostMessageW(window.handle, _WM_CLOSE, 0, 0):
            raise ToolError(f"Windows did not allow closing {window.title}.")

    def press_media_key(self, action: str, times: int = 1) -> None:
        for _ in range(times):
            _user32.keybd_event(MEDIA_KEYS[action], 0, _KEY_EXTENDED, 0)
            _user32.keybd_event(MEDIA_KEYS[action], 0, _KEY_EXTENDED | _KEY_UP, 0)

    def press_save_replay(self) -> None:
        """Press Alt+F10, which makes NVIDIA Instant Replay save its recording.

        Players often hold Shift or Ctrl, and Alt+Shift+F10 would turn Instant Replay
        off instead. So this waits for those keys, and lets go of them if it has to.
        They aren't pressed again, because a key could then get stuck.
        """
        def held() -> list[int]:
            return [k for k in _SHORTCUT_BREAKERS if _user32.GetAsyncKeyState(k) & 0x8000]

        def key(code: int, flags: int = 0) -> None:
            _user32.keybd_event(code, _user32.MapVirtualKeyW(code, 0), flags, 0)

        deadline = time.monotonic() + 2
        while held() and time.monotonic() < deadline:
            time.sleep(0.02)
        for code in held():
            extended = _KEY_EXTENDED if code in (0xA3, 0x5B, 0x5C) else 0
            key(code, _KEY_UP | extended)
        key(_VK_MENU)
        key(_VK_F10)
        time.sleep(0.06)  # long enough for programs that only look now and then
        key(_VK_F10, _KEY_UP)
        key(_VK_MENU, _KEY_UP)

    @staticmethod
    def _check(window: Window) -> None:
        if not _user32.IsWindow(window.handle):
            raise ToolError(f"{window.title} is no longer open.")
