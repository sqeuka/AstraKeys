"""Roblox-exclusive keyboard output for Windows.

The legacy background controller posts messages to the Roblox HWND and may be
ignored by the game. The application uses the focused controller instead:
normal keyboard input is permitted only while the verified Roblox Player
window is the active foreground window. Neither controller falls back to an
unrestricted target when its Roblox checks fail.
"""
from __future__ import annotations

import logging
import os
import platform
from threading import RLock
from typing import Any, ClassVar

from .keyboard import PlaybackOutputError

logger = logging.getLogger("AstraKeys.roblox_input")


class RobloxInputTargetError(PlaybackOutputError):
    """Raised when a Roblox window is not available for targeted input."""


class RobloxBackgroundKeyboardController:
    """Legacy HWND-message transport, not a supported Roblox background-input path.

    Roblox experiences may ignore posted window messages and documented input
    events are focus-bound. This class is retained only for compatibility and
    must never be advertised as a working background playback implementation.
    """

    requires_target_window = True
    supports_background_target = False

    WM_KEYDOWN = 0x0100
    WM_KEYUP = 0x0101

    _SPECIAL_VK: ClassVar[dict[str, int]] = {
        "shift": 0x10,
        "shift_l": 0x10,
        "shift_r": 0x10,
        "ctrl": 0x11,
        "ctrl_l": 0x11,
        "ctrl_r": 0x11,
        "control": 0x11,
        "control_l": 0x11,
        "control_r": 0x11,
        "alt": 0x12,
        "alt_l": 0x12,
        "alt_r": 0x12,
        "up": 0x26,
        "down": 0x28,
        "left": 0x25,
        "right": 0x27,
        "space": 0x20,
        "enter": 0x0D,
        "tab": 0x09,
        "esc": 0x1B,
        "escape": 0x1B,
        "backspace": 0x08,
    }
    _OEM_VK: ClassVar[dict[str, int]] = {
        ";": 0xBA,
        "=": 0xBB,
        ",": 0xBC,
        "-": 0xBD,
        ".": 0xBE,
        "/": 0xBF,
        "`": 0xC0,
        "[": 0xDB,
        "\\": 0xDC,
        "]": 0xDD,
        "'": 0xDE,
    }
    _EXTENDED_VK: ClassVar[set[int]] = {
        0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
        0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0xA3, 0xA5,
    }

    def __init__(
        self,
        window_backend: Any,
        *,
        user32: Any | None = None,
        platform_name: str | None = None,
    ) -> None:
        self.window_backend = window_backend
        self.platform_name = platform_name or platform.system()
        self._user32 = user32
        self._lock = RLock()
        self._held: dict[tuple[str, str], tuple[int, int, bool]] = {}
        # A playback session binds one verified Player HWND. Re-enumerating all
        # desktop windows before every note adds avoidable latency and jitter.
        self._bound_target: int | None = None
        self.import_error: Exception | None = None

        if self.platform_name != "Windows" and os.name != "nt":
            return
        if self._user32 is None:
            try:
                import ctypes
                self._user32 = ctypes.windll.user32
            except Exception as exc:  # noqa: BLE001 - optional native API
                self.import_error = exc

    @property
    def available(self) -> bool:
        return bool(
            self.platform_name == "Windows"
            and self._user32 is not None
            and getattr(self.window_backend, "available", False)
        )

    @property
    def target_status(self) -> str:
        """Return ready, missing, minimized, or unavailable for the UI."""
        if not self.available:
            return "unavailable"
        try:
            handle = self.window_backend.find_roblox_window()
            if handle is None:
                return "missing"
            state = self.window_backend.get_window_state(handle)
            if (
                state is None
                or not state.visible
                or "roblox" not in state.title.casefold()
                or "studio" in state.title.casefold()
            ):
                return "missing"
            if state.minimized:
                return "minimized"
            return "ready"
        except Exception as exc:  # noqa: BLE001 - windows can close during enumeration
            logger.debug("Could not inspect Roblox input target: %s", exc)
            return "missing"

    @property
    def target_available(self) -> bool:
        return self.target_status == "ready"

    @staticmethod
    def _key_name(key: Any) -> str:
        if isinstance(key, str):
            return key.strip().lower()
        name = getattr(key, "name", None)
        if isinstance(name, str) and name:
            return name.lower()
        rendered = str(key).strip().lower()
        return rendered.removeprefix("key.")

    @classmethod
    def _virtual_key(cls, key: Any) -> int:
        name = cls._key_name(key)
        if name in cls._SPECIAL_VK:
            return cls._SPECIAL_VK[name]
        if len(name) == 1:
            if "a" <= name <= "z":
                return ord(name.upper())
            if "0" <= name <= "9":
                return ord(name)
            if name in cls._OEM_VK:
                return cls._OEM_VK[name]
        raise ValueError(f"Unsupported Roblox keyboard key: {key!r}")

    @classmethod
    def _identity(cls, key: Any) -> tuple[str, str]:
        name = cls._key_name(key)
        if len(name) == 1:
            return ("char", name)
        return ("special", name)

    def _is_roblox_handle(self, handle: int) -> bool:
        """Guard against a destroyed HWND being recycled for another app."""
        try:
            state = self.window_backend.get_window_state(int(handle))
            return bool(
                state is not None
                and "roblox" in state.title.casefold()
                and "studio" not in state.title.casefold()
            )
        except Exception as exc:  # noqa: BLE001 - handle may be destroyed between checks
            logger.debug("Could not verify Roblox HWND %s: %s", handle, exc)
            return False

    def bind_target(self, handle: int | None) -> bool:
        """Bind one verified Roblox Player HWND for the current play session."""
        if not self.available or handle is None:
            return False
        try:
            target = int(handle)
            state = self.window_backend.get_window_state(target)
        except (TypeError, ValueError, OverflowError):
            return False
        if (
            state is None
            or not state.visible
            or "roblox" not in state.title.casefold()
            or "studio" in state.title.casefold()
            or state.minimized
        ):
            return False
        with self._lock:
            self._bound_target = target
        return True

    def _resolve_target(self) -> int:
        if not self.available:
            raise RobloxInputTargetError(
                "Roblox-only keyboard input is unavailable on this system."
            )
        # Once a session has bound its target, never silently retarget to a
        # different Roblox window if the original HWND disappears or is reused.
        handle = self._bound_target
        if handle is None:
            handle = self.window_backend.find_roblox_window()
        if handle is None:
            raise RobloxInputTargetError(
                "Roblox Player was not found. Open the game before starting playback."
            )
        state = self.window_backend.get_window_state(handle)
        if (
            state is None
            or not state.visible
            or "roblox" not in state.title.casefold()
            or "studio" in state.title.casefold()
        ):
            raise RobloxInputTargetError(
                "The Roblox Player window is no longer available."
            )
        if state.minimized:
            raise RobloxInputTargetError(
                "Restore the Roblox Player window; minimized games may not receive input."
            )
        return int(handle)

    def _scan_code(self, virtual_key: int) -> int:
        mapper = getattr(self._user32, "MapVirtualKeyW", None)
        if not callable(mapper):
            return 0
        try:
            return int(mapper(int(virtual_key), 0)) & 0xFF
        except Exception as exc:  # noqa: BLE001 - scan code is an optional hint
            logger.debug("Could not map virtual key %s to a scan code: %s", virtual_key, exc)
            return 0

    def _lparam(self, virtual_key: int, *, key_up: bool) -> int:
        scan = self._scan_code(virtual_key)
        extended = virtual_key in self._EXTENDED_VK
        value = 1 | (scan << 16)
        if extended:
            value |= 1 << 24
        if key_up:
            value |= (1 << 30) | (1 << 31)
        return value

    def _post(self, handle: int, message: int, virtual_key: int, *, key_up: bool) -> None:
        poster = getattr(self.window_backend, "post_message", None)
        if not callable(poster):
            raise RobloxInputTargetError(
                "The Windows window backend cannot post targeted keyboard messages."
            )
        if (
            not self.window_backend.is_window(handle)
            or not self._is_roblox_handle(handle)
        ):
            raise RobloxInputTargetError(
                "The Roblox Player window disappeared before the key event was sent."
            )
        try:
            result = poster(
                int(handle),
                int(message),
                int(virtual_key),
                self._lparam(virtual_key, key_up=key_up),
            )
        except Exception as exc:  # native window may reject the message
            raise RobloxInputTargetError(
                f"Could not send a key message to Roblox: {exc}"
            ) from exc
        if result is False:
            raise RobloxInputTargetError("Windows rejected a Roblox key message.")

    def press(self, key: Any) -> None:
        """Send key-down to Roblox only; never use the foreground window."""
        identity = self._identity(key)
        virtual_key = self._virtual_key(key)
        with self._lock:
            if identity in self._held:
                return
            handle = self._resolve_target()
            self._post(handle, self.WM_KEYDOWN, virtual_key, key_up=False)
            self._held[identity] = (
                handle,
                virtual_key,
                virtual_key in self._EXTENDED_VK,
            )

    def release(self, key: Any) -> None:
        """Send key-up to the exact window that received the matching key-down."""
        identity = self._identity(key)
        with self._lock:
            held = self._held.pop(identity, None)
            if held is None:
                return
            handle, virtual_key, _extended = held
            try:
                if (
                    self.window_backend.is_window(handle)
                    and self._is_roblox_handle(handle)
                ):
                    self._post(handle, self.WM_KEYUP, virtual_key, key_up=True)
            except Exception as exc:  # noqa: BLE001 - releases must stay best-effort
                logger.debug("Could not release targeted Roblox key %s: %s", key, exc)

    def release_all(self) -> None:
        """Best-effort release of all keys held by this controller."""
        with self._lock:
            held = list(self._held.values())
            self._held.clear()
            for handle, virtual_key, _extended in held:
                try:
                    if (
                        self.window_backend.is_window(handle)
                        and self._is_roblox_handle(handle)
                    ):
                        self._post(handle, self.WM_KEYUP, virtual_key, key_up=True)
                except Exception as exc:  # noqa: BLE001 - window may have disappeared
                    logger.debug("Could not release Roblox key %s: %s", virtual_key, exc)



class RobloxFocusedKeyboardController(RobloxBackgroundKeyboardController):
    """Send real keyboard input only while the Roblox Player owns foreground focus.

    Roblox frequently ignores synthetic WM_KEYDOWN/WM_KEYUP window messages.
    This controller instead delegates to the platform keyboard controller (the
    same SendInput path used by normal foreground playback), but verifies the
    Roblox HWND before every key-down so notes are never intentionally sent to
    another application's focused window.
    """

    supports_background_target = False

    def __init__(
        self,
        window_backend: Any,
        keyboard_controller: Any,
        *,
        platform_name: str | None = None,
    ) -> None:
        # The parent supplies the hardened Roblox HWND validation and status
        # model. Its PostMessage-only user32 handle is not used by this class.
        super().__init__(
            window_backend,
            user32=object(),
            platform_name=platform_name,
        )
        self._keyboard_controller = keyboard_controller

    @property
    def available(self) -> bool:
        return bool(
            self.platform_name == "Windows"
            and self._keyboard_controller is not None
            and getattr(self.window_backend, "available", False)
        )

    @property
    def target_status(self) -> str:
        """Show when Roblox exists but is not the active foreground window."""
        status = RobloxBackgroundKeyboardController.target_status.fget(self)
        if status != "ready":
            return status
        handle = self.window_backend.find_roblox_window()
        foreground = getattr(
            self.window_backend, "get_foreground_window", lambda: None
        )()
        return "ready" if foreground == handle else "not_focused"

    @property
    def target_available(self) -> bool:
        # Focus can be requested by the playback startup path, so target
        # availability must not depend on focus itself.
        return (
            RobloxBackgroundKeyboardController.target_status.fget(self)
            == "ready"
        )

    def is_target_focused(self) -> bool:
        """Return whether the bound Roblox Player still owns keyboard focus."""
        if not self.available:
            return False
        with self._lock:
            handle = self._bound_target
        if handle is None:
            handle = self.window_backend.find_roblox_window()
        if (
            handle is None
            or not self.window_backend.is_window(handle)
            or not self._is_roblox_handle(handle)
        ):
            return False
        foreground = getattr(
            self.window_backend, "get_foreground_window", lambda: None
        )()
        return foreground == handle

    def press(self, key: Any) -> None:
        """Press through the real keyboard backend only when Roblox is focused."""
        identity = self._identity(key)
        with self._lock:
            if identity in self._held:
                return
            handle = self._resolve_target()
            foreground = getattr(
                self.window_backend, "get_foreground_window", lambda: None
            )()
            if foreground != handle:
                raise RobloxInputTargetError(
                    "Roblox Player must be the active foreground window. "
                    "Focus the game and start playback again."
                )
            try:
                self._keyboard_controller.press(key)
            except Exception as exc:
                # A low-level controller can fail after partially applying a
                # key-down. Pair it with a best-effort key-up before surfacing
                # the failure to the playback transport.
                try:
                    self._keyboard_controller.release(key)
                except Exception as release_exc:  # noqa: BLE001 - cleanup is best effort
                    logger.debug(
                        "Could not undo a failed Roblox key press: %s", release_exc
                    )
                raise RobloxInputTargetError(
                    f"Could not send keyboard input to the focused Roblox Player: {exc}"
                ) from exc

            # Focus can change between the preflight query and SendInput. It
            # cannot be made atomic with ordinary keyboard injection, but a
            # postflight check prevents the transport from continuing to emit
            # later notes after that race has already happened.
            current_foreground = getattr(
                self.window_backend, "get_foreground_window", lambda: None
            )()
            if current_foreground != handle:
                # The key-down succeeded, so retain ownership before attempting
                # its compensating key-up. If that release fails, the playback
                # cleanup path can retry it rather than losing the held-key edge.
                self._held[identity] = (handle, key, False)
                try:
                    self.release(key)
                except RobloxInputTargetError as exc:
                    logger.debug(
                        "Could not undo a key after Roblox focus changed: %s", exc
                    )
                raise RobloxInputTargetError(
                    "Roblox lost foreground focus during key dispatch. "
                    "Playback was stopped to avoid sending further notes elsewhere."
                )
            self._held[identity] = (handle, key, False)

    def release(self, key: Any) -> None:
        """Release only a key previously pressed by this controller."""
        identity = self._identity(key)
        with self._lock:
            held = self._held.get(identity)
            if held is None:
                return
            try:
                # A key-up must be paired even when focus changes mid-chord;
                # it does not generate a character in the newly focused app.
                self._keyboard_controller.release(held[1])
            except PlaybackOutputError:
                raise
            except Exception as exc:
                # Keep the held record so stop/release-all can retry a driver
                # that failed or disconnected while applying the key-up.
                raise RobloxInputTargetError(
                    f"Could not release focused Roblox key {key!r}: {exc}"
                ) from exc
            self._held.pop(identity, None)

    def release_all(self) -> None:
        """Release owned keys, retaining failed key-ups for a later retry."""
        failures = []
        with self._lock:
            for identity, held in tuple(self._held.items()):
                try:
                    self._keyboard_controller.release(held[1])
                except Exception as exc:  # noqa: BLE001 - continue releasing other owned keys
                    failures.append((held[1], exc))
                else:
                    self._held.pop(identity, None)

        if failures:
            key, error = failures[0]
            raise RobloxInputTargetError(
                f"Could not release {len(failures)} focused Roblox key(s); "
                f"the first failed key was {key!r}: {error}"
            ) from error
