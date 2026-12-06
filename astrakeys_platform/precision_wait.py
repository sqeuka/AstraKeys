"""High-resolution, short-slice waiting for accurate timed playback."""

from __future__ import annotations

import ctypes
import platform
import time
from ctypes import wintypes
from typing import Any


class PrecisionWaiter:
    """Wait for short playback deadlines without coarse Windows sleep jitter.

    Windows uses CREATE_WAITABLE_TIMER_HIGH_RESOLUTION when the OS exposes it.
    Other platforms keep Python's monotonic sleep implementation. The caller
    should use short slices and re-check pause/stop state after each wait.
    """

    _CREATE_WAITABLE_TIMER_HIGH_RESOLUTION = 0x00000002
    _TIMER_ALL_ACCESS = 0x001F0003
    _WAIT_OBJECT_0 = 0x00000000
    _WAIT_FAILED = 0xFFFFFFFF
    _INFINITE = 0xFFFFFFFF

    def __init__(self, *, platform_name: str | None = None, kernel32: Any = None):
        self._kernel32 = kernel32
        self._handle = None
        self._owns_api = False
        current_platform = platform_name or platform.system()
        if current_platform != "Windows" and kernel32 is None:
            return

        try:
            if self._kernel32 is None:
                self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                self._owns_api = True
                self._configure_signatures(self._kernel32)
            create_timer = getattr(self._kernel32, "CreateWaitableTimerExW")
            self._handle = create_timer(
                None,
                None,
                self._CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                self._TIMER_ALL_ACCESS,
            )
        except (AttributeError, OSError, TypeError, ValueError):
            self._handle = None

    @staticmethod
    def _configure_signatures(kernel32) -> None:
        kernel32.CreateWaitableTimerExW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        kernel32.CreateWaitableTimerExW.restype = wintypes.HANDLE
        kernel32.SetWaitableTimer.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_longlong),
            wintypes.LONG,
            wintypes.LPVOID,
            wintypes.LPVOID,
            wintypes.BOOL,
        ]
        kernel32.SetWaitableTimer.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

    @property
    def high_resolution_available(self) -> bool:
        return self._handle is not None

    def wait(self, seconds: float) -> None:
        """Wait at least the requested relative duration, falling back safely."""
        try:
            duration = float(seconds)
        except (TypeError, ValueError, OverflowError):
            return
        if duration <= 0:
            return

        if self._handle is not None:
            due_time = ctypes.c_longlong(
                -max(1, int(duration * 10_000_000))
            )
            try:
                armed = self._kernel32.SetWaitableTimer(
                    self._handle,
                    ctypes.byref(due_time),
                    0,
                    None,
                    None,
                    False,
                )
                if armed:
                    result = self._kernel32.WaitForSingleObject(
                        self._handle, self._INFINITE
                    )
                    if result == self._WAIT_OBJECT_0:
                        return
            except (OSError, TypeError, ValueError):
                pass
        time.sleep(duration)

    def close(self) -> None:
        """Release the native timer handle, if one was created."""
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            self._kernel32.CloseHandle(handle)
        except (OSError, AttributeError, TypeError):
            pass
