"""Cross-platform native window discovery and activation.

Windows uses the existing Win32 backend. macOS uses Quartz window metadata and
NSRunningApplication activation. Linux uses wmctrl/xprop on X11; native
Wayland sessions without an X11 display are reported as unsupported rather
than pretending window tracking is available.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
from collections.abc import Iterable, Mapping
from typing import Any

from .windows import WindowState, WindowsWindowBackend

logger = logging.getLogger("AstraKeys.windowing")


class UnavailableWindowBackend:
    """Capability-safe fallback when the native window APIs are unavailable."""

    available = False

    def list_visible_windows(
        self,
        *,
        exclude_handles: Iterable[int] = (),
    ) -> list[tuple[str, int]]:
        del exclude_handles
        return []

    def find_roblox_window(self) -> int | None:
        return None

    def activate_window(self, handle: int | None) -> bool:
        del handle
        return False

    def resolve_window(
        self,
        title: str,
        *,
        preferred_handle: int | None = None,
    ) -> int | None:
        del title, preferred_handle
        return None

    def get_window_state(self, handle: int) -> WindowState | None:
        del handle
        return None


class _WindowLookupMixin:
    """Shared title-based lookup for native window backends."""

    def find_roblox_window(self) -> int | None:
        for title, handle in self.list_visible_windows():
            normalized = title.casefold()
            if "roblox" in normalized and "studio" not in normalized:
                return handle
        return None

    def resolve_window(
        self,
        title: str,
        *,
        preferred_handle: int | None = None,
    ) -> int | None:
        if not title:
            return None
        if preferred_handle is not None:
            state = self.get_window_state(preferred_handle)
            if state is not None and state.title == title:
                return preferred_handle
        for window_title, handle in self.list_visible_windows():
            if window_title == title:
                return handle
        return None


class MacOSWindowBackend(_WindowLookupMixin):
    """Window metadata and app activation through Quartz and AppKit."""

    def __init__(
        self,
        *,
        quartz: Any | None = None,
        appkit: Any | None = None,
        platform_name: str | None = None,
    ):
        self._quartz = quartz
        self._appkit = appkit
        self.import_error: Exception | None = None

        if (platform_name or platform.system()) != "Darwin":
            return
        if self._quartz is not None and self._appkit is not None:
            return
        try:
            import AppKit as native_appkit
            import Quartz as native_quartz
        except Exception as exc:  # noqa: BLE001 - PyObjC is optional
            self.import_error = exc
            return
        self._quartz = self._quartz or native_quartz
        self._appkit = self._appkit or native_appkit

    @property
    def available(self) -> bool:
        return (
            self._quartz is not None
            and self._appkit is not None
            and callable(getattr(self._quartz, "CGWindowListCopyWindowInfo", None))
        )

    def _value(self, info: Mapping[str, Any], key_name: str, default: Any = None) -> Any:
        key = getattr(self._quartz, key_name, key_name)
        return info.get(key, default)

    def _window_info(self, *, include_offscreen: bool = False) -> list[Mapping[str, Any]]:
        if not self.available:
            return []
        option_name = (
            "kCGWindowListOptionAll"
            if include_offscreen
            else "kCGWindowListOptionOnScreenOnly"
        )
        option = getattr(self._quartz, option_name, 0)
        null_window = getattr(self._quartz, "kCGNullWindowID", 0)
        try:
            items = self._quartz.CGWindowListCopyWindowInfo(option, null_window)
            return list(items or [])
        except Exception as exc:  # noqa: BLE001 - Screen Recording permissions may restrict metadata
            logger.debug("Could not enumerate macOS windows: %s", exc)
            return []

    def _find_info(self, handle: int) -> Mapping[str, Any] | None:
        for info in self._window_info(include_offscreen=True):
            try:
                if int(self._value(info, "kCGWindowNumber", -1)) == int(handle):
                    return info
            except (TypeError, ValueError, OverflowError):
                continue
        return None

    def list_visible_windows(
        self,
        *,
        exclude_handles: Iterable[int] = (),
    ) -> list[tuple[str, int]]:
        excluded = {int(handle) for handle in exclude_handles}
        windows: list[tuple[str, int]] = []
        for info in self._window_info():
            try:
                handle = int(self._value(info, "kCGWindowNumber", -1))
                layer = int(self._value(info, "kCGWindowLayer", 0))
                owner_pid = int(self._value(info, "kCGWindowOwnerPID", -1))
            except (TypeError, ValueError, OverflowError):
                continue
            # Qt WIds are not guaranteed to match Quartz CGWindowNumbers.
            # Exclude our own process so the overlay cannot target AstraKeys.
            if (
                handle < 0
                or handle in excluded
                or layer != 0
                or owner_pid == os.getpid()
            ):
                continue
            title = str(
                self._value(info, "kCGWindowName", "")
                or self._value(info, "kCGWindowOwnerName", "")
            ).strip()
            if title:
                windows.append((title, handle))
        return sorted(windows, key=lambda item: (item[0].casefold(), item[1]))

    def activate_window(self, handle: int | None) -> bool:
        if not self.available or handle is None:
            return False
        info = self._find_info(handle)
        if info is None:
            return False
        try:
            process_id = int(self._value(info, "kCGWindowOwnerPID", 0))
            if process_id <= 0:
                return False
            application = (
                self._appkit.NSRunningApplication
                .runningApplicationWithProcessIdentifier_(process_id)
            )
            if application is None:
                return False
            option = getattr(
                self._appkit,
                "NSApplicationActivateIgnoringOtherApps",
                1 << 1,
            )
            return bool(application.activateWithOptions_(option))
        except Exception as exc:  # noqa: BLE001 - macOS may reject activation without Accessibility permission
            logger.debug("Could not activate macOS window %s: %s", handle, exc)
            return False

    def get_window_state(self, handle: int) -> WindowState | None:
        info = self._find_info(handle)
        if info is None:
            return None
        try:
            title = str(
                self._value(info, "kCGWindowName", "")
                or self._value(info, "kCGWindowOwnerName", "")
            ).strip()
            bounds = self._value(info, "kCGWindowBounds", {}) or {}
            left = round(float(bounds.get("X", 0)))
            top = round(float(bounds.get("Y", 0)))
            width = round(float(bounds.get("Width", 0)))
            height = round(float(bounds.get("Height", 0)))
            visible = bool(self._value(info, "kCGWindowIsOnscreen", True))
            return WindowState(
                title=title,
                visible=visible,
                minimized=not visible,
                bounds=(left, top, left + width, top + height),
            )
        except (TypeError, ValueError, OverflowError, AttributeError) as exc:
            logger.debug("Could not read macOS window %s: %s", handle, exc)
            return None


class LinuxX11WindowBackend(_WindowLookupMixin):
    """X11 window tracking using wmctrl, with optional xprop visibility state."""

    def __init__(
        self,
        *,
        wmctrl_path: str | None = None,
        xprop_path: str | None = None,
        env: Mapping[str, str] | None = None,
        command_runner: Any = subprocess.run,
        which: Any = shutil.which,
        platform_name: str | None = None,
    ):
        self._wmctrl_path = wmctrl_path
        self._xprop_path = xprop_path
        self._env = dict(os.environ if env is None else env)
        self._command_runner = command_runner
        self.import_error: Exception | None = None

        if (platform_name or platform.system()) != "Linux":
            return
        if not self._wmctrl_path:
            self._wmctrl_path = which("wmctrl")
        if not self._xprop_path:
            self._xprop_path = which("xprop")

    @property
    def available(self) -> bool:
        # wmctrl controls X11/XWayland windows. It cannot enumerate native
        # Wayland surfaces when no X11 display is exposed.
        return bool(self._wmctrl_path and self._env.get("DISPLAY"))

    def _run(self, arguments: list[str]):
        try:
            return self._command_runner(
                arguments,
                check=False,
                capture_output=True,
                text=True,
                timeout=2,
                env=self._env,
            )
        except Exception as exc:  # noqa: BLE001 - window manager commands are optional
            logger.debug("Window command failed (%s): %s", arguments[0], exc)
            return None

    def _window_entries(self) -> list[tuple[str, int, int, int, int, int]]:
        if not self.available:
            return []
        result = self._run([self._wmctrl_path, "-lG"])
        if result is None or result.returncode != 0:
            return []
        windows = []
        for line in (result.stdout or "").splitlines():
            parts = line.split(maxsplit=7)
            if len(parts) < 8:
                continue
            try:
                handle = int(parts[0], 16)
                left, top, width, height = (int(value) for value in parts[2:6])
            except (TypeError, ValueError, OverflowError):
                continue
            title = parts[7].strip()
            if title:
                windows.append((title, handle, left, top, width, height))
        return windows

    def list_visible_windows(
        self,
        *,
        exclude_handles: Iterable[int] = (),
    ) -> list[tuple[str, int]]:
        excluded = {int(handle) for handle in exclude_handles}
        return sorted(
            (
                (title, handle)
                for title, handle, _left, _top, _width, _height in self._window_entries()
                if handle not in excluded
            ),
            key=lambda item: (item[0].casefold(), item[1]),
        )

    def is_window(self, handle: int | None) -> bool:
        return handle is not None and any(
            existing == int(handle)
            for _title, existing, _left, _top, _width, _height in self._window_entries()
        )

    def activate_window(self, handle: int | None) -> bool:
        if not self.available or handle is None or not self.is_window(handle):
            return False
        result = self._run([self._wmctrl_path, "-ia", hex(int(handle))])
        return result is not None and result.returncode == 0

    def get_window_state(self, handle: int) -> WindowState | None:
        entry = next(
            (
                item for item in self._window_entries()
                if item[1] == int(handle)
            ),
            None,
        )
        if entry is None:
            return None
        title, _handle, left, top, width, height = entry
        minimized = False
        if self._xprop_path:
            result = self._run([
                self._xprop_path,
                "-id",
                hex(int(handle)),
                "_NET_WM_STATE",
            ])
            if result is not None and result.returncode == 0:
                minimized = "_NET_WM_STATE_HIDDEN" in (result.stdout or "")
        return WindowState(
            title=title,
            visible=not minimized,
            minimized=minimized,
            bounds=(left, top, left + width, top + height),
        )


def create_window_backend(
    *,
    platform_name: str | None = None,
    quartz: Any | None = None,
    appkit: Any | None = None,
    wmctrl_path: str | None = None,
    xprop_path: str | None = None,
    env: Mapping[str, str] | None = None,
    command_runner: Any = subprocess.run,
    which: Any = shutil.which,
):
    """Create the best supported window backend for the current desktop."""
    system = (platform_name or platform.system()).casefold()
    if system in {"windows", "win32", "nt"}:
        return WindowsWindowBackend()
    if system in {"darwin", "macos", "mac os x"}:
        backend = MacOSWindowBackend(
            quartz=quartz,
            appkit=appkit,
            platform_name="Darwin",
        )
        return backend if backend.available else UnavailableWindowBackend()
    if system == "linux":
        backend = LinuxX11WindowBackend(
            wmctrl_path=wmctrl_path,
            xprop_path=xprop_path,
            env=env,
            command_runner=command_runner,
            which=which,
            platform_name="Linux",
        )
        return backend if backend.available else UnavailableWindowBackend()
    return UnavailableWindowBackend()
