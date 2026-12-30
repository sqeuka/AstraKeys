"""Windows-native window and physical-key APIs for AstraKeys.

The rest of the application imports this module safely on every platform.
Windows-only libraries are loaded lazily and the backend reports unavailable
capabilities instead of leaking Win32 imports into the GUI or playback logic.
"""

import logging
import os
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, ClassVar

logger = logging.getLogger("AstraKeys.windows")


@dataclass(frozen=True)
class WindowState:
    title: str
    visible: bool
    minimized: bool
    bounds: tuple[int, int, int, int]


class WindowsWindowBackend:
    """Optional wrapper around pywin32 and DWM window APIs."""

    def __init__(
        self,
        *,
        win32gui: Any | None = None,
        win32con: Any | None = None,
        platform_name: str | None = None,
    ):
        self._win32gui = win32gui
        self._win32con = win32con
        self.import_error: Exception | None = None

        if self._win32gui is not None and self._win32con is not None:
            return
        if (platform_name or os.name) != "nt":
            return

        try:
            import win32con as native_win32con
            import win32gui as native_win32gui
        except Exception as exc:  # noqa: BLE001 - optional platform dependency
            self.import_error = exc
            return

        self._win32gui = native_win32gui
        self._win32con = native_win32con

    @property
    def available(self) -> bool:
        return self._win32gui is not None and self._win32con is not None

    def list_visible_windows(
        self,
        *,
        exclude_handles: Iterable[int] = (),
    ) -> list[tuple[str, int]]:
        if not self.available:
            return []

        excluded = {int(handle) for handle in exclude_handles}
        windows: list[tuple[str, int]] = []

        def collect(handle: int, _extra: object) -> bool:
            try:
                if handle in excluded or not self._win32gui.IsWindowVisible(handle):
                    return True
                title = self._win32gui.GetWindowText(handle).strip()
                if not title:
                    return True
                try:
                    class_name = self._win32gui.GetClassName(handle)
                    if class_name in {"Shell_TrayWnd", "Progman", "WorkerW"}:
                        return True
                except Exception as exc:  # noqa: BLE001 - class names are not required
                    logger.debug("Could not inspect native window class: %s", exc)
                windows.append((title, int(handle)))
            except Exception as exc:  # noqa: BLE001 - windows may disappear during enumeration
                logger.debug("Skipped native window %s: %s", handle, exc)
            return True

        try:
            self._win32gui.EnumWindows(collect, None)
        except Exception as exc:  # noqa: BLE001 - EnumWindows reports driver/system failures
            logger.warning("Could not enumerate native windows: %s", exc)
            return []
        return sorted(windows, key=lambda item: (item[0].casefold(), item[1]))

    def find_roblox_window(self) -> int | None:
        for title, handle in self.list_visible_windows():
            normalized = title.casefold()
            if "roblox" in normalized and "studio" not in normalized:
                return handle
        return None

    def activate_window(self, handle: int | None) -> bool:
        if not self.available or handle is None:
            return False
        try:
            self._win32gui.ShowWindow(handle, self._win32con.SW_RESTORE)
            focused = self._win32gui.SetForegroundWindow(handle)
            # Some pywin32 versions expose successful calls as None; only an
            # explicit false result means Windows refused the foreground request.
            if focused is not None and not bool(focused):
                logger.debug("Windows refused foreground activation for %s", handle)
                return False
            return True
        except Exception as exc:  # noqa: BLE001 - native window may disappear
            logger.debug("Could not activate native window %s: %s", handle, exc)
            return False

    def get_foreground_window(self) -> int | None:
        """Return the current foreground HWND, or None when unavailable."""
        if not self.available:
            return None
        try:
            handle = self._win32gui.GetForegroundWindow()
            return int(handle) if handle else None
        except Exception as exc:  # noqa: BLE001 - foreground may change during query
            logger.debug("Could not read the foreground window: %s", exc)
            return None

    def is_window(self, handle: int | None) -> bool:
        if not self.available or handle is None:
            return False
        try:
            return bool(self._win32gui.IsWindow(handle))
        except Exception as exc:  # noqa: BLE001 - native handle may become invalid
            logger.debug("Could not validate native window %s: %s", handle, exc)
            return False

    def post_message(
        self,
        handle: int,
        message: int,
        wparam: int,
        lparam: int,
    ) -> bool:
        """Post a native message to one explicit window without changing focus."""
        if not self.available or not self.is_window(handle):
            return False
        try:
            self._win32gui.PostMessage(
                int(handle), int(message), int(wparam), int(lparam)
            )
            # PyWin32 commonly returns None on success and raises on failure.
            return True
        except Exception as exc:  # noqa: BLE001 - native window may reject the message
            logger.debug("Could not post message to native window %s: %s", handle, exc)
            return False

    def resolve_window(
        self,
        title: str,
        *,
        preferred_handle: int | None = None,
    ) -> int | None:
        if not self.available or not title:
            return None
        if preferred_handle is not None and self.is_window(preferred_handle):
            try:
                if (
                    self._win32gui.IsWindowVisible(preferred_handle)
                    and self._win32gui.GetWindowText(preferred_handle).strip() == title
                ):
                    return preferred_handle
            except Exception as exc:  # noqa: BLE001 - preferred window can close during lookup
                logger.debug("Could not reuse native window %s: %s", preferred_handle, exc)

        for window_title, handle in self.list_visible_windows():
            if window_title == title:
                return handle
        return None

    def get_window_state(self, handle: int) -> WindowState | None:
        if not self.is_window(handle):
            return None
        try:
            title = self._win32gui.GetWindowText(handle).strip()
            visible = bool(self._win32gui.IsWindowVisible(handle))
            minimized = bool(self._win32gui.IsIconic(handle))
            left, top, right, bottom = self._win32gui.GetWindowRect(handle)
            return WindowState(
                title=title,
                visible=visible,
                minimized=minimized,
                bounds=(int(left), int(top), int(right), int(bottom)),
            )
        except Exception as exc:  # noqa: BLE001 - native window may disappear during query
            logger.debug("Could not read native window %s: %s", handle, exc)
            return None

    def set_caption_colors(
        self,
        handle: int,
        *,
        background: tuple[int, int, int],
        text: tuple[int, int, int],
        border: tuple[int, int, int],
    ) -> bool:
        """Apply DWM caption colors; return False when DWM is unavailable."""
        if not self.available:
            return False
        try:
            import ctypes

            dwmapi = ctypes.WinDLL("dwmapi")
            dwmapi.DwmSetWindowAttribute.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint,
                ctypes.c_void_p,
                ctypes.c_uint,
            ]
            dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

            for attribute, rgb in (
                (35, background),
                (36, text),
                (34, border),
            ):
                red, green, blue = (max(0, min(255, int(value))) for value in rgb)
                colorref = red | (green << 8) | (blue << 16)
                value = ctypes.c_uint(colorref)
                result = dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(int(handle)),
                    attribute,
                    ctypes.byref(value),
                    ctypes.sizeof(value),
                )
                # DwmSetWindowAttribute returns HRESULT; negative values are failures.
                if int(result) < 0:
                    logger.debug(
                        "DWM rejected caption attribute %s with HRESULT 0x%08X",
                        attribute,
                        int(result) & 0xFFFFFFFF,
                    )
                    return False
            return True
        except Exception as exc:  # noqa: BLE001 - DWM may be unavailable or reject this window
            logger.debug("Could not set native caption colors: %s", exc)
            return False


class WindowsKeyStateBackend:
    """Poll physical key state through GetAsyncKeyState on Windows."""

    # Virtual-key codes for the unshifted US keyboard layout. AstraKeys note
    # notation is based on physical QWERTY positions, not the active Windows
    # text layout, so these common keys must not be resolved via VkKeyScanA.
    _KNOWN_VK: ClassVar[dict[str, int]] = {
        "-": 0xBD,
        "=": 0xBB,
        "[": 0xDB,
        "]": 0xDD,
        ";": 0xBA,
        "'": 0xDE,
        ",": 0xBC,
        ".": 0xBE,
        "/": 0xBF,
        "\\": 0xDC,
        "`": 0xC0,
    }
    _SHIFTED_VK: ClassVar[dict[str, int]] = {
        "!": 0x31,
        "@": 0x32,
        "#": 0x33,
        "$": 0x34,
        "%": 0x35,
        "^": 0x36,
        "&": 0x37,
        "*": 0x38,
        "(": 0x39,
        ")": 0x30,
        "_": 0xBD,
        "+": 0xBB,
        "{": 0xDB,
        "}": 0xDD,
        ":": 0xBA,
        '"': 0xDE,
        "<": 0xBC,
        ">": 0xBE,
        "?": 0xBF,
        "|": 0xDC,
        "~": 0xC0,
    }
    _VK_SHIFT = 0x10
    _VK_CONTROL = 0x11
    _VK_MENU = 0x12
    _MOD_SHIFT = 0x01
    _MOD_CONTROL = 0x02
    _MOD_ALT = 0x04

    def __init__(
        self,
        *,
        user32: Any | None = None,
        platform_name: str | None = None,
    ):
        self._user32 = user32
        self.import_error: Exception | None = None
        self._cached_keys: frozenset[str] = frozenset()
        self._cached_vk: dict[str, tuple[int, int]] = {}

        if self._user32 is not None or (platform_name or os.name) != "nt":
            return
        try:
            import ctypes

            self._user32 = ctypes.windll.user32
        except Exception as exc:  # noqa: BLE001 - unavailable outside Windows
            self.import_error = exc

    @property
    def available(self) -> bool:
        return self._user32 is not None

    def _virtual_key(self, key: str) -> tuple[int, int] | None:
        """Return (virtual-key, required modifier flags) for a notation key."""
        if key in self._KNOWN_VK:
            return self._KNOWN_VK[key], 0
        if key in self._SHIFTED_VK:
            return self._SHIFTED_VK[key], self._MOD_SHIFT
        if len(key) != 1:
            return None

        # Preserve physical QWERTY mapping regardless of the active Windows
        # input language. Uppercase notation means Shift + the same letter.
        if "a" <= key <= "z" or "A" <= key <= "Z":
            return ord(key.upper()), self._MOD_SHIFT if key.isupper() else 0
        if "0" <= key <= "9":
            return ord(key), 0

        try:
            value = int(self._user32.VkKeyScanA(ord(key)))
            scan = value & 0xFFFF
            if value == -1 or scan == 0xFFFF:
                return None
            virtual_key = scan & 0xFF
            modifiers = (scan >> 8) & 0xFF
            supported_modifiers = (
                self._MOD_SHIFT | self._MOD_CONTROL | self._MOD_ALT
            )
            if modifiers & ~supported_modifiers:
                return None
            return (virtual_key, modifiers) if virtual_key else None
        except Exception as exc:  # noqa: BLE001 - key may not map in the active layout
            logger.debug("Could not resolve virtual key for %r: %s", key, exc)
            return None

    def _is_key_down(self, virtual_key: int) -> bool:
        try:
            return bool(int(self._user32.GetAsyncKeyState(virtual_key)) & 0x8000)
        except Exception as exc:  # noqa: BLE001 - polling can fail for a single key
            logger.debug("Could not poll virtual key %s: %s", virtual_key, exc)
            return False

    def _modifiers_match(self, required_modifiers: int) -> bool:
        """Require the exact Shift/Ctrl/Alt state that produces this character."""
        modifier_keys = (
            (self._MOD_SHIFT, self._VK_SHIFT),
            (self._MOD_CONTROL, self._VK_CONTROL),
            (self._MOD_ALT, self._VK_MENU),
        )
        return all(
            self._is_key_down(virtual_key) == bool(required_modifiers & flag)
            for flag, virtual_key in modifier_keys
        )

    def _cache_key_mappings(self, keys: Iterable[str]) -> None:
        current_keys = frozenset(str(key) for key in keys if isinstance(key, str))
        if current_keys == self._cached_keys:
            return
        self._cached_vk = {}
        for key in current_keys:
            mapping = self._virtual_key(key)
            if mapping is not None:
                self._cached_vk[key] = mapping
        self._cached_keys = current_keys

    def any_physical_pressed(self, keys: Iterable[str]) -> bool:
        """Detect configured physical keys regardless of Shift/Ctrl/Alt state.

        This is intended for dedicated pedal keys: modifiers must not turn a
        held physical pedal into a different character between hook and poll.
        """
        if not self.available:
            return False
        self._cache_key_mappings(keys)
        return any(
            self._is_key_down(virtual_key)
            for virtual_key, _required_modifiers in self._cached_vk.values()
        )

    def any_pressed(self, keys: Iterable[str]) -> bool:
        if not self.available:
            return False

        self._cache_key_mappings(keys)
        for virtual_key, required_modifiers in self._cached_vk.values():
            if not self._modifiers_match(required_modifiers):
                continue
            if self._is_key_down(virtual_key):
                return True
        return False
