"""Window and media-key control through the Windows API."""

from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass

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
_VK_MENU = 0x12


@dataclass(frozen=True)
class Window:
    handle: int
    title: str


if sys.platform == "win32":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi")
    _EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    class _MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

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
                    found.append(Window(handle, buffer.value))
            return True

        _user32.EnumWindows(_EnumProc(visit), 0)
        return found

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

    @staticmethod
    def _check(window: Window) -> None:
        if not _user32.IsWindow(window.handle):
            raise ToolError(f"{window.title} is no longer open.")
