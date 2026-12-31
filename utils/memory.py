"""Gives memory that is no longer used back to the system."""

from __future__ import annotations

import ctypes
import gc
import sys


def release_unused_memory() -> None:
    """The speech models free about 1 GB, but the C library keeps most of it for later."""
    gc.collect()
    try:
        if sys.platform == "win32":
            ctypes.CDLL("ucrtbase")._heapmin()
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            kernel32.SetProcessWorkingSetSize.argtypes = [
                ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t,
            ]
            everything = ctypes.c_size_t(-1).value  # lets go of all that isn't in use
            kernel32.SetProcessWorkingSetSize(
                kernel32.GetCurrentProcess(), everything, everything
            )
        elif sys.platform == "linux":
            ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass  # only a saving, never needed
