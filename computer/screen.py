"""Takes a picture of a window or the screen. It only ever exists in memory."""

from __future__ import annotations

import ctypes
import math
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage

from core.tools import ToolError

Box = tuple[int, int, int, int]  # left, top, right, bottom, in real pixels

SMALL = 400_000  # pixels. A smaller window, such as an error message, is enlarged
MIN_SIDE = 60  # a window with less than this on the screen isn't worth a picture


@dataclass(frozen=True)
class View:
    """What is on the screen at this moment."""

    screen: Box
    title: str = ""
    program: str = ""  # such as notepad.exe
    window: Box | None = None  # None when no window is open


@dataclass(frozen=True)
class Picture:
    png: bytes
    shows: str  # in words, such as: the window “Untitled - Notepad” (notepad.exe)


if sys.platform == "win32":
    import os
    from ctypes import wintypes

    from computer.windows_api import Window, WindowsDesktop, _dwmapi, _EnumProc, _MonitorInfo, _user32

    _gdi32 = ctypes.WinDLL("gdi32")
    _HIDDEN = 0x11  # WDA_EXCLUDEFROMCAPTURE: on the screen, but not in pictures of it
    _COPY = 0x00CC0020 | 0x40000000  # with see-through windows
    # Overlays (NVIDIA's covers the whole screen, unseen), tool bars and the like.
    _NOT_REAL = 0x00000020 | 0x00000080 | 0x08000000
    _SHELL = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")

    class _BitmapInfo(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD), ("colors", wintypes.DWORD * 3),
        ]

    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    _gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.BitBlt.argtypes = [
        wintypes.HDC, *([ctypes.c_int] * 4), wintypes.HDC, ctypes.c_int, ctypes.c_int,
        wintypes.DWORD,
    ]
    _gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
        ctypes.POINTER(_BitmapInfo), wintypes.UINT,
    ]
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]


class WindowsScreen:
    """The real screen. Tests replace it with a stand-in."""

    def view(self) -> View:
        """The window that the user is looking at: the front one that isn't A.R.C."""
        window = self._front()
        monitor = _user32.MonitorFromWindow(window.handle if window else None, 1)
        info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
        if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            raise ToolError("Windows did not report the screen size.")
        screen = _box(info.rcMonitor)
        if window is None:
            return View(screen)
        frame = wintypes.RECT()  # without the invisible edges that GetWindowRect counts
        if _dwmapi.DwmGetWindowAttribute(
            window.handle, 9, ctypes.byref(frame), ctypes.sizeof(frame)
        ):
            return View(screen)
        return View(screen, window.title, WindowsDesktop.program(window), _box(frame))

    @staticmethod
    def _front() -> Window | None:
        front = _user32.GetForegroundWindow()
        process = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(front, ctypes.byref(process))
        kind = ctypes.create_unicode_buffer(100)
        _user32.GetClassNameW(front, kind, 100)
        if front and process.value != os.getpid() and kind.value not in _SHELL:
            # Asked while using it. It may have no title, as some error messages do.
            title = ctypes.create_unicode_buffer(300)
            _user32.GetWindowTextW(front, title, 300)
            return Window(front, title.value, process.value)
        for window in WindowsDesktop().windows():
            if not _user32.IsIconic(window.handle) and not (
                _user32.GetWindowLongW(window.handle, -20) & _NOT_REAL
            ):
                return window
        return None

    def grab(self, box: Box) -> QImage:
        """Copy this part of the screen, as if A.R.C.'s own windows weren't there."""
        hidden = []
        for handle in self._own_windows():
            if _user32.SetWindowDisplayAffinity(handle, _HIDDEN):
                hidden.append(handle)
        try:
            if hidden:
                _dwmapi.DwmFlush()
                time.sleep(0.05)
                _dwmapi.DwmFlush()  # The screen has been drawn again without them.
            return self._copy(box)
        finally:
            for handle in hidden:
                _user32.SetWindowDisplayAffinity(handle, 0)

    @staticmethod
    def _own_windows() -> list[int]:
        found = []

        def visit(handle, _):
            process = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(handle, ctypes.byref(process))
            if process.value == os.getpid() and _user32.IsWindowVisible(handle):
                found.append(handle)
            return True

        _user32.EnumWindows(_EnumProc(visit), 0)
        return found

    @staticmethod
    def _copy(box: Box) -> QImage:
        left, top, right, bottom = box
        width, height = right - left, bottom - top
        screen = _user32.GetDC(None)
        memory = _gdi32.CreateCompatibleDC(screen)
        bitmap = _gdi32.CreateCompatibleBitmap(screen, width, height)
        try:
            before = _gdi32.SelectObject(memory, bitmap)
            copied = _gdi32.BitBlt(memory, 0, 0, width, height, screen, left, top, _COPY)
            _gdi32.SelectObject(memory, before)
            info = _BitmapInfo(
                biSize=40, biWidth=width, biHeight=-height, biPlanes=1, biBitCount=32
            )
            data = ctypes.create_string_buffer(width * height * 4)
            if not copied or not _gdi32.GetDIBits(
                memory, bitmap, 0, height, data, ctypes.byref(info), 0
            ):
                raise ToolError("Windows did not allow a picture of the screen.")
            return QImage(
                data.raw, width, height, width * 4, QImage.Format.Format_RGB32
            ).copy()
        finally:
            _gdi32.DeleteObject(bitmap)
            _gdi32.DeleteDC(memory)
            _user32.ReleaseDC(None, screen)


def _box(rect) -> Box:
    return rect.left, rect.top, rect.right, rect.bottom


def _overlap(a: Box, b: Box) -> Box:
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def _is_black(image: QImage) -> bool:
    tiny = image.scaled(40, 40, mode=Qt.TransformationMode.SmoothTransformation)
    return all(
        max(tiny.pixelColor(x, y).getRgb()[:3]) < 4
        for x in range(tiny.width()) for y in range(tiny.height())
    )


def _fit(image: QImage, max_pixels: int) -> QImage:
    pixels = image.width() * image.height()
    scale = min(math.sqrt(max_pixels / pixels), 2 if pixels < SMALL else 1)
    if scale == 1:
        return image
    return image.scaled(
        max(1, int(image.width() * scale)), max(1, int(image.height() * scale)),
        mode=Qt.TransformationMode.SmoothTransformation,
    )


class Camera:
    def __init__(self, screen: WindowsScreen | None = None) -> None:
        self._screen = screen or WindowsScreen()
        self._lock = threading.Lock()  # a stopped picture may still be finishing

    def take(self, whole: bool, max_pixels: int) -> Picture:
        """A picture of the window in front, or of the whole screen that it is on."""
        with self._lock:
            view = self._screen.view()
            box, shows = view.screen, "the whole screen"
            if view.window and not whole:
                part = _overlap(view.window, view.screen)
                if min(part[2] - part[0], part[3] - part[1]) >= MIN_SIDE:
                    title = " ".join(view.title.split())[:120]
                    box = part
                    shows = f"the window “{title}”" if title else "a window without a title"
                    if view.program:
                        shows += f" ({view.program})"
            image = self._screen.grab(box)
        if _is_black(image):
            raise ToolError(
                "The picture came out black. Protected videos and some full-screen games "
                "can't be captured. For a game, borderless window mode usually helps."
            )
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        _fit(image, max_pixels).save(buffer, "PNG")
        return Picture(bytes(buffer.data()), shows)


TakePicture = Callable[[bool, int], Picture]
