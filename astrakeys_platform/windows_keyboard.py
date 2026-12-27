"""Layout-independent physical QWERTY keyboard output for Windows."""

from __future__ import annotations

import ctypes
import os
import threading
from collections.abc import Callable, Mapping
from typing import Any, ClassVar

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_uint32),
        ("wParamL", ctypes.c_uint16),
        ("wParamH", ctypes.c_uint16),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("union",)
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("union", INPUT_UNION),
    ]


class WindowsScanCodeKeyboardController:
    """Send physical US-QWERTY scan codes with Win32 SendInput.

    Characters are interpreted as physical keyboard positions, not as text
    translated through the currently active Windows input language. Shift,
    Ctrl and navigation keys are sent through the same low-level mechanism.
    """

    name = "windows-scan-code"

    _CHAR_SCANCODES: ClassVar[Mapping[str, int]] = {
        "1": 0x02,
        "2": 0x03,
        "3": 0x04,
        "4": 0x05,
        "5": 0x06,
        "6": 0x07,
        "7": 0x08,
        "8": 0x09,
        "9": 0x0A,
        "0": 0x0B,
        "-": 0x0C,
        "=": 0x0D,
        "q": 0x10,
        "w": 0x11,
        "e": 0x12,
        "r": 0x13,
        "t": 0x14,
        "y": 0x15,
        "u": 0x16,
        "i": 0x17,
        "o": 0x18,
        "p": 0x19,
        "[": 0x1A,
        "]": 0x1B,
        "a": 0x1E,
        "s": 0x1F,
        "d": 0x20,
        "f": 0x21,
        "g": 0x22,
        "h": 0x23,
        "j": 0x24,
        "k": 0x25,
        "l": 0x26,
        ";": 0x27,
        "'": 0x28,
        "`": 0x29,
        "\\": 0x2B,
        "z": 0x2C,
        "x": 0x2D,
        "c": 0x2E,
        "v": 0x2F,
        "b": 0x30,
        "n": 0x31,
        "m": 0x32,
        ",": 0x33,
        ".": 0x34,
        "/": 0x35,
    }

    _SPECIAL_SCANCODES: ClassVar[Mapping[str, tuple[int, bool]]] = {
        "esc": (0x01, False),
        "escape": (0x01, False),
        "backspace": (0x0E, False),
        "tab": (0x0F, False),
        "enter": (0x1C, False),
        "return": (0x1C, False),
        "ctrl": (0x1D, False),
        "ctrl_l": (0x1D, False),
        "ctrl_r": (0x1D, True),
        "shift": (0x2A, False),
        "shift_l": (0x2A, False),
        "shift_r": (0x36, False),
        "alt": (0x38, False),
        "alt_l": (0x38, False),
        "alt_r": (0x38, True),
        "space": (0x39, False),
        "caps_lock": (0x3A, False),
        "f1": (0x3B, False),
        "f2": (0x3C, False),
        "f3": (0x3D, False),
        "f4": (0x3E, False),
        "f5": (0x3F, False),
        "f6": (0x40, False),
        "f7": (0x41, False),
        "f8": (0x42, False),
        "f9": (0x43, False),
        "f10": (0x44, False),
        "f11": (0x57, False),
        "f12": (0x58, False),
        "home": (0x47, True),
        "up": (0x48, True),
        "page_up": (0x49, True),
        "left": (0x4B, True),
        "right": (0x4D, True),
        "end": (0x4F, True),
        "down": (0x50, True),
        "page_down": (0x51, True),
        "insert": (0x52, True),
        "delete": (0x53, True),
    }

    def __init__(
        self,
        *,
        user32: Any | None = None,
        platform_name: str | None = None,
        focus_guard: Callable[[], bool] | None = None,
    ):
        platform = os.name if platform_name is None else platform_name
        if user32 is None and platform != "nt":
            raise OSError("Windows scan-code output is available only on Windows")

        self._user32 = user32 if user32 is not None else ctypes.windll.user32
        self._focus_guard = focus_guard
        self._state_lock = threading.RLock()
        self._held_scan_codes: set[tuple[int, bool]] = set()
        self._held_scan_code_refs: dict[tuple[int, bool], int] = {}
        send_input = self._user32.SendInput
        if hasattr(send_input, "argtypes"):
            send_input.argtypes = [
                ctypes.c_uint32,
                ctypes.POINTER(INPUT),
                ctypes.c_int,
            ]
            send_input.restype = ctypes.c_uint32

    @staticmethod
    def _special_name(key: object) -> str | None:
        name = getattr(key, "name", None)
        if isinstance(name, str) and name:
            return name.casefold()

        rendered = str(key).strip().casefold()
        for prefix in ("key.", "<key.", "<"):
            rendered = rendered.removeprefix(prefix)
        return rendered.removesuffix(">") or None

    @classmethod
    def _resolve_key(cls, key: object) -> tuple[int, bool]:
        if isinstance(key, str) and len(key) == 1:
            character = key.casefold()
            scan_code = cls._CHAR_SCANCODES.get(character)
            if scan_code is not None:
                return scan_code, False

        name = cls._special_name(key)
        special = cls._SPECIAL_SCANCODES.get(name or "")
        if special is not None:
            return special

        raise ValueError(f"Unsupported physical keyboard key: {key!r}")

    def _send_resolved(
        self,
        scan_code: int,
        extended: bool,
        *,
        key_up: bool,
    ) -> None:
        flags = KEYEVENTF_SCANCODE
        if key_up:
            flags |= KEYEVENTF_KEYUP
        if extended:
            flags |= KEYEVENTF_EXTENDEDKEY

        keyboard_input = KEYBDINPUT(
            0,
            scan_code,
            flags,
            0,
            0,
        )
        item = INPUT(
            type=INPUT_KEYBOARD,
            union=INPUT_UNION(ki=keyboard_input),
        )
        buffer = (INPUT * 1)(item)
        inserted = int(
            self._user32.SendInput(
                1,
                buffer,
                ctypes.sizeof(INPUT),
            )
        )
        if inserted != 1:
            get_last_error = getattr(self._user32, "GetLastError", None)
            error_code = int(get_last_error()) if callable(get_last_error) else 0
            action = "release" if key_up else "press"
            raise OSError(
                error_code,
                f"Windows SendInput could not {action} scan code 0x{scan_code:02X}",
            )

    def press(self, key: object) -> None:
        """Press one character position or supported special key."""
        scan_code, extended = self._resolve_key(key)
        with self._state_lock:
            if self._focus_guard is not None:
                try:
                    focus_is_valid = bool(self._focus_guard())
                except Exception as exc:  # noqa: BLE001 - focus inspection must fail closed
                    raise PermissionError(
                        "Roblox Player foreground focus could not be verified."
                    ) from exc
                if not focus_is_valid:
                    raise PermissionError(
                        "Roblox Player must own foreground focus before synthetic input."
                    )
            identity = (scan_code, extended)
            references = self._held_scan_code_refs.get(identity, 0)
            if references:
                # Multiple application operations can share a temporary
                # modifier (for example Shift in two overlapping chords).
                # Keep the OS key-down until the last owner releases it.
                self._held_scan_code_refs[identity] = references + 1
                return
            self._send_resolved(scan_code, extended, key_up=False)
            self._held_scan_code_refs[identity] = 1
            self._held_scan_codes.add(identity)

    def release(self, key: object) -> None:
        """Release one character position or supported special key."""
        scan_code, extended = self._resolve_key(key)
        with self._state_lock:
            identity = (scan_code, extended)
            # Never inject an unmatched key-up: the physical key may belong to
            # the user, or the corresponding synthetic key-down may have failed.
            references = self._held_scan_code_refs.get(identity, 0)
            if references <= 0:
                return
            if references > 1:
                self._held_scan_code_refs[identity] = references - 1
                return
            self._send_resolved(scan_code, extended, key_up=True)
            self._held_scan_code_refs.pop(identity, None)
            self._held_scan_codes.discard(identity)

    def release_all(self) -> bool:
        """Retry key-up for every scan code this controller still owns.

        Failed releases remain tracked so a later shutdown/stop can retry them.
        This includes temporary Shift/Ctrl modifiers, not only piano notes.
        """
        with self._state_lock:
            succeeded = True
            for scan_code, extended in tuple(self._held_scan_code_refs):
                identity = (scan_code, extended)
                try:
                    self._send_resolved(scan_code, extended, key_up=True)
                except Exception:  # noqa: BLE001 - always retain failed key-ups for retry
                    succeeded = False
                else:
                    self._held_scan_code_refs.pop(identity, None)
                    self._held_scan_codes.discard(identity)
            return succeeded
