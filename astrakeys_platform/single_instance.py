"""Windows single-instance guard backed by a named kernel mutex."""

from __future__ import annotations

import ctypes
import logging
import os
from collections.abc import Callable
from typing import Any

logger = logging.getLogger("AstraKeys.single_instance")

MUTEX_NAME = r"Local\AstraKeys.Desktop.SingleInstance"
ERROR_ALREADY_EXISTS = 183


class WindowsSingleInstanceGuard:
    """Hold one per-user-session mutex for the lifetime of the desktop process."""

    def __init__(
        self,
        *,
        kernel32: Any | None = None,
        last_error: Callable[[], int] | None = None,
        platform_name: str | None = None,
    ):
        self.enabled = (os.name if platform_name is None else platform_name) == "nt"
        self.acquired = True
        self._kernel32 = None
        self._handle = None
        if not self.enabled:
            return

        if kernel32 is None:
            kernel32 = ctypes.windll.kernel32
        self._kernel32 = kernel32

        create_mutex = kernel32.CreateMutexW
        close_handle = kernel32.CloseHandle
        if hasattr(create_mutex, "argtypes"):
            create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            create_mutex.restype = ctypes.c_void_p

        release_mutex = getattr(kernel32, "ReleaseMutex", None)
        if hasattr(release_mutex, "argtypes"):
            release_mutex.argtypes = [ctypes.c_void_p]
            release_mutex.restype = ctypes.c_int

        if hasattr(close_handle, "argtypes"):
            close_handle.argtypes = [ctypes.c_void_p]
            close_handle.restype = ctypes.c_int

        if last_error is None:
            if kernel32 is not None and hasattr(kernel32, "GetLastError"):
                last_error = kernel32.GetLastError
            else:
                last_error = ctypes.get_last_error

        if hasattr(kernel32, "SetLastError"):
            kernel32.SetLastError(0)
        elif hasattr(ctypes, "set_last_error"):
            ctypes.set_last_error(0)
        handle = create_mutex(None, True, MUTEX_NAME)
        error_code = int(last_error())
        if not handle:
            raise OSError(error_code, "Could not create the AstraKeys instance mutex")

        if error_code == ERROR_ALREADY_EXISTS:
            self.acquired = False
            close_handle(handle)
            logger.info("AstraKeys is already running in this Windows session")
            return

        self._handle = handle
        logger.debug("Acquired AstraKeys single-instance mutex")

    def close(self) -> None:
        """Release and close the mutex handle when the main event loop exits."""
        handle = self._handle
        self._handle = None
        if handle is None or self._kernel32 is None:
            return
        try:
            self._kernel32.ReleaseMutex(handle)
        except Exception as exc:  # noqa: BLE001 - handle may already be released at process exit
            logger.debug("Could not release AstraKeys instance mutex: %s", exc)
        try:
            self._kernel32.CloseHandle(handle)
        except Exception as exc:  # noqa: BLE001 - Windows closes remaining handles at process exit
            logger.debug("Could not close AstraKeys instance mutex: %s", exc)
