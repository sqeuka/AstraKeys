"""High-resolution, short-slice waiting for accurate timed playback."""

from __future__ import annotations

import ctypes
import math
import platform
import time
from ctypes import wintypes
from typing import Any

from astrakeys_core.native_playback import spin_wait_ns as _native_spin_wait_ns


class PrecisionWaiter:
    """Wait for short playback deadlines without coarse Windows sleep jitter.

    Windows first tries CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, then falls
    back to a standard Windows waitable timer when the high-resolution flag is
    unsupported. Other platforms (and unsupported Windows APIs) use sleep.
    The caller should use short slices and re-check pause/stop state after each
    wait.
    """

    _CREATE_WAITABLE_TIMER_HIGH_RESOLUTION = 0x00000002
    _TIMER_ALL_ACCESS = 0x001F0003
    _WAIT_OBJECT_0 = 0x00000000
    _WAIT_FAILED = 0xFFFFFFFF
    _INFINITE = 0xFFFFFFFF

    def __init__(self, *, platform_name: str | None = None, kernel32: Any = None):
        self._kernel32 = kernel32
        self._handle = None
        self._high_resolution_handle = False
        self._owns_api = False
        current_platform = platform_name or platform.system()
        if current_platform != "Windows" and kernel32 is None:
            return

        try:
            if self._kernel32 is None:
                self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                self._owns_api = True
                self._configure_signatures(self._kernel32)
            create_timer = getattr(
                self._kernel32, "CreateWaitableTimerExW", None
            )
            if create_timer is not None:
                handle = create_timer(
                    None,
                    None,
                    self._CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                    self._TIMER_ALL_ACCESS,
                )
                if handle:
                    self._handle = handle
                    self._high_resolution_handle = True
        except (AttributeError, OSError, TypeError, ValueError):
            self._handle = None

        # Older Windows versions or restricted environments may reject the
        # high-resolution creation flag. A regular waitable timer is still a
        # better native fallback than immediately returning to time.sleep().
        if self._handle is None:
            try:
                create_timer = getattr(
                    self._kernel32, "CreateWaitableTimerW", None
                )
                if create_timer is not None:
                    handle = create_timer(None, False, None)
                    self._handle = handle if handle else None
            except (AttributeError, OSError, TypeError, ValueError):
                self._handle = None

    @staticmethod
    def _configure_signatures(kernel32) -> None:
        create_high_resolution = getattr(
            kernel32, "CreateWaitableTimerExW", None
        )
        if create_high_resolution is not None:
            create_high_resolution.argtypes = [
                wintypes.LPCWSTR,
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
            ]
            create_high_resolution.restype = wintypes.HANDLE

        create_standard = getattr(kernel32, "CreateWaitableTimerW", None)
        if create_standard is not None:
            create_standard.argtypes = [
                wintypes.LPCWSTR,
                wintypes.BOOL,
                wintypes.LPCWSTR,
            ]
            create_standard.restype = wintypes.HANDLE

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
        return self._handle is not None and self._high_resolution_handle

    @property
    def waitable_timer_available(self) -> bool:
        return self._handle is not None

    def wait(self, seconds: float) -> None:
        """Wait at least the requested relative duration, falling back safely."""
        try:
            duration = float(seconds)
        except (TypeError, ValueError, OverflowError):
            return
        if not math.isfinite(duration) or duration <= 0:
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

    def wait_until(self, deadline: float, *, cancel_fn=None) -> bool:
        """Wait for a monotonic deadline, remaining cancellable between slices.

        Native waits are capped at 5 ms so transport changes remain responsive.
        The final 500 microseconds use the optional Rust spin primitive when
        available, otherwise a bounded monotonic Python loop.
        """
        try:
            target = float(deadline)
        except (TypeError, ValueError, OverflowError):
            return False
        if not math.isfinite(target):
            return False

        while True:
            remaining = target - time.perf_counter()
            if remaining <= 0:
                return True
            if cancel_fn is not None and cancel_fn():
                return False

            native_spin_window = 0.002
            if remaining > native_spin_window:
                self.wait(min(0.005, remaining - native_spin_window))
                continue

            # Rust releases the GIL while spinning for the final 500
            # microseconds. Transport cancellation is checked just before
            # entering this bounded window.
            spin_duration_ns = max(1, math.ceil(remaining * 1_000_000_000))
            if _native_spin_wait_ns(spin_duration_ns):
                return True

            # Pure-Python fallback keeps the same bounded final-window behavior.
            while True:
                remaining = target - time.perf_counter()
                if remaining <= 0:
                    return True
                if cancel_fn is not None and cancel_fn():
                    return False

    def close(self) -> None:
        """Release the native timer handle, preserving it when close fails."""
        handle = self._handle
        if handle is None:
            return
        try:
            closed = self._kernel32.CloseHandle(handle)
        except (OSError, AttributeError, TypeError) as exc:
            # Keep the handle so ApplicationRuntime.stop() can retry cleanup.
            raise OSError("Could not close the native waitable timer handle.") from exc
        if closed is not None and not bool(closed):
            # CloseHandle returns BOOL; ctypes reports failure as zero.
            raise OSError("Windows CloseHandle failed for the native waitable timer.")
        self._handle = None
        self._high_resolution_handle = False
