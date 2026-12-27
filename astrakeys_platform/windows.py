"""Windows-native window and physical-key APIs for AstraKeys.

The rest of the application imports this module safely on every platform.
Windows-only libraries are loaded lazily and the backend reports unavailable
capabilities instead of leaking Win32 imports into the GUI or playback logic.
"""

import logging
import os
from collections.abc import Callable, Iterable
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
    """Optional wrapper around Win32 window, process identity and focus APIs."""

    def __init__(
        self,
        *,
        win32gui: Any | None = None,
        win32con: Any | None = None,
        process_name_lookup: Callable[[int], str | None] | None = None,
        process_id_lookup: Callable[[int], int | None] | None = None,
        platform_name: str | None = None,
    ):
        self._win32gui = win32gui
        self._win32con = win32con
        self._process_name_lookup = process_name_lookup
        self._process_id_lookup = process_id_lookup
        self._roblox_process_id: int | None = None
        self.import_error: Exception | None = None

        if self._win32gui is None or self._win32con is None:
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

        if (
            self._process_name_lookup is None or self._process_id_lookup is None
        ) and (platform_name or os.name) == "nt":
            try:
                import win32api
                import win32process

                if self._process_name_lookup is None:
                    def lookup_process_name(handle: int) -> str | None:
                        _thread_id, process_id = win32process.GetWindowThreadProcessId(handle)
                        access = (
                            self._win32con.PROCESS_QUERY_INFORMATION
                            | self._win32con.PROCESS_VM_READ
                        )
                        process = win32api.OpenProcess(access, False, process_id)
                        try:
                            image_path = win32process.GetModuleFileNameEx(process, 0)
                        finally:
                            win32api.CloseHandle(process)
                        return os.path.basename(image_path)

                    self._process_name_lookup = lookup_process_name

                if self._process_id_lookup is None:
                    def lookup_process_id(handle: int) -> int | None:
                        _thread_id, process_id = win32process.GetWindowThreadProcessId(handle)
                        return int(process_id)

                    self._process_id_lookup = lookup_process_id
            except Exception as exc:  # noqa: BLE001 - process inspection may be restricted
                logger.debug("Roblox process identity lookup is unavailable: %s", exc)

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

    def _process_name(self, handle: int) -> str | None:
        if self._process_name_lookup is None:
            return None
        try:
            name = self._process_name_lookup(handle)
            return os.path.basename(name).casefold() if name else None
        except Exception as exc:  # noqa: BLE001 - process may exit or deny queries
            logger.debug("Could not inspect process for window %s: %s", handle, exc)
            return None

    def _process_id(self, handle: int) -> int | None:
        """Return a window's PID without opening/reading its executable path."""
        if self._process_id_lookup is None:
            return None
        try:
            process_id = self._process_id_lookup(handle)
            resolved = int(process_id) if process_id is not None else 0
            return resolved if resolved > 0 else None
        except Exception as exc:  # noqa: BLE001 - windows may exit during PID lookup
            logger.debug("Could not read process ID for window %s: %s", handle, exc)
            return None

    def find_roblox_window(self) -> int | None:
        if not self.available:
            return None

        candidates: list[tuple[int, int, int | None]] = []
        for title, handle in self.list_visible_windows():
            normalized_title = title.casefold()
            process_name = self._process_name(handle)
            # Window titles are user-controlled and browsers can display
            # "Roblox" in a tab title. Never infer a game process from a title:
            # if process identity is unavailable, fail closed and send no input.
            if process_name != "robloxplayerbeta.exe":
                continue
            title_matches = (
                "roblox" in normalized_title
                and "studio" not in normalized_title
            )
            if not title_matches:
                continue
            try:
                is_foreground = (
                    self._win32gui.GetForegroundWindow() == handle
                )
            except Exception:  # noqa: BLE001 - HWND can disappear during focus inspection
                is_foreground = False
            priority = 0 if is_foreground else 1
            candidates.append((priority, handle, self._process_id(handle)))

        if not candidates:
            self._roblox_process_id = None
            return None

        _priority, handle, process_id = min(candidates)
        self._roblox_process_id = process_id
        return handle

    def is_roblox_foreground(self) -> bool:
        """Return True only when Roblox Player itself owns foreground focus."""
        if not self.available:
            return False
        try:
            handle = self._win32gui.GetForegroundWindow()
            if not handle or not self._win32gui.IsWindow(handle):
                return False
            if not self._win32gui.IsWindowVisible(handle):
                return False
            title = self._win32gui.GetWindowText(handle).strip().casefold()
            if "roblox" not in title or "studio" in title:
                return False
            # The executable was validated once when the target window was
            # selected. On every note we only compare the foreground HWND's
            # PID with that cached trusted PID; do not OpenProcess/read the
            # executable path in a high-frequency playback loop.
            if self._roblox_process_id is not None:
                return self._process_id(handle) == self._roblox_process_id
            # Injectable/legacy backends without a PID API retain a secure,
            # slower process-name fallback.
            return self._process_name(handle) == "robloxplayerbeta.exe"
        except Exception as exc:  # noqa: BLE001 - foreground windows can change during inspection
            logger.debug("Could not verify Roblox foreground focus: %s", exc)
            return False

    def activate_window(self, handle: int | None) -> bool:
        if not self.available or handle is None or not self.is_window(handle):
            return False
        try:
            if not self._win32gui.IsWindowVisible(handle):
                return False
            self._win32gui.ShowWindow(handle, self._win32con.SW_RESTORE)
            self._win32gui.SetForegroundWindow(handle)
            foreground = self._win32gui.GetForegroundWindow()
            if foreground != handle:
                logger.warning(
                    "Windows refused foreground activation for hwnd=%s; current hwnd=%s",
                    handle,
                    foreground,
                )
                return False
            return True
        except Exception as exc:  # noqa: BLE001 - native window may disappear
            logger.debug("Could not activate native window %s: %s", handle, exc)
            return False

    def is_window(self, handle: int | None) -> bool:
        if not self.available or handle is None:
            return False
        try:
            return bool(self._win32gui.IsWindow(handle))
        except Exception as exc:  # noqa: BLE001 - native handle may become invalid
            logger.debug("Could not validate native window %s: %s", handle, exc)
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
                dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(int(handle)),
                    attribute,
                    ctypes.byref(value),
                    ctypes.sizeof(value),
                )
            return True
        except Exception as exc:  # noqa: BLE001 - DWM may be unavailable or reject this window
            logger.debug("Could not set native caption colors: %s", exc)
            return False


class WindowsKeyStateBackend:
    """Poll physical key state through GetAsyncKeyState on Windows."""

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
    _SHIFTED_VK: ClassVar[dict[str, tuple[int, int]]] = {
        "!": (0x31, 0x01),
        "@": (0x32, 0x01),
        "#": (0x33, 0x01),
        "$": (0x34, 0x01),
        "%": (0x35, 0x01),
        "^": (0x36, 0x01),
        "&": (0x37, 0x01),
        "*": (0x38, 0x01),
        "(": (0x39, 0x01),
        ")": (0x30, 0x01),
        "_": (0xBD, 0x01),
        "+": (0xBB, 0x01),
        "{": (0xDB, 0x01),
        "}": (0xDD, 0x01),
        ":": (0xBA, 0x01),
        '"': (0xDE, 0x01),
        "<": (0xBC, 0x01),
        ">": (0xBE, 0x01),
        "?": (0xBF, 0x01),
        "|": (0xDC, 0x01),
        "~": (0xC0, 0x01),
    }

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
        """Map one configured character to (VK, required VkKeyScan modifier bits)."""
        if key in self._KNOWN_VK:
            return self._KNOWN_VK[key], 0
        if key in self._SHIFTED_VK:
            return self._SHIFTED_VK[key]
        if len(key) != 1:
            return None
        # The Roblox piano's A-Z keys are physical QWERTY positions. Resolve
        # them directly from VK_A..VK_Z so Russian/other active layouts cannot
        # redirect the pedal watchdog to a different character mapping.
        if "a" <= key <= "z":
            return ord(key.upper()), 0
        if "A" <= key <= "Z":
            return ord(key), 0x01

        try:
            # VkKeyScanW returns the virtual key in the low byte and modifier
            # requirements in the high byte: Shift=1, Ctrl=2, Alt=4.
            scanner = getattr(self._user32, "VkKeyScanW", None)
            if scanner is None:
                scanner = getattr(self._user32, "VkKeyScanA", None)
            if scanner is None:
                return None
            value = int(scanner(ord(key)))
            if value == -1:
                return None
            virtual_key = value & 0xFF
            modifiers = (value >> 8) & 0xFF
            return (virtual_key, modifiers) if virtual_key else None
        except Exception as exc:  # noqa: BLE001 - key may not map in the active layout
            logger.debug("Could not resolve virtual key for %r: %s", key, exc)
            return None

    def any_pressed(self, keys: Iterable[str]) -> bool:
        if not self.available:
            return False

        current_keys = frozenset(str(key) for key in keys if isinstance(key, str))
        if current_keys != self._cached_keys:
            self._cached_vk = {}
            for key in current_keys:
                mapping = self._virtual_key(key)
                if mapping is not None:
                    self._cached_vk[key] = mapping
            self._cached_keys = current_keys

        modifier_virtual_keys = {0x01: 0x10, 0x02: 0x11, 0x04: 0x12}
        for virtual_key, required_modifiers in self._cached_vk.values():
            try:
                if not (int(self._user32.GetAsyncKeyState(virtual_key)) & 0x8000):
                    continue
                modifiers_down = True
                for flag, modifier_vk in modifier_virtual_keys.items():
                    is_down = bool(
                        int(self._user32.GetAsyncKeyState(modifier_vk)) & 0x8000
                    )
                    is_required = bool(required_modifiers & flag)
                    if is_down != is_required:
                        modifiers_down = False
                        break
                if modifiers_down:
                    return True
            except Exception as exc:  # noqa: BLE001 - polling can fail for a single key
                logger.debug("Could not poll virtual key %s: %s", virtual_key, exc)
                continue
        return False
