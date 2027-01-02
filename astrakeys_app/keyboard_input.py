"""Application-level routing for normalized global keyboard events.

The router knows about keyboard events and hotkey syntax, but delegates commands,
pedal transitions and manual note capture to injected callbacks. It does not
depend on Qt, a playback bot, files or a concrete keyboard-hook implementation.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from astrakeys_core.notes import (
    _WINDOWS_VK_BASE_CHARS,
    SHIFT_SYMBOL_MAP,
    KeyboardKeyState,
    is_valid_key,
    normalize_keyboard_char,
)

logger = logging.getLogger("AstraKeys.keyboard_input")


class KeyboardInputRouter:
    """Normalize physical key edges and route them to application callbacks."""

    def __init__(
        self,
        *,
        backend: Any,
        get_hotkeys: Callable[[], Mapping[str, object]],
        get_pedal_keys: Callable[[], Iterable[str]],
        on_hotkey: Callable[[str], object],
        on_pedal_state: Callable[[bool], object],
        on_note_event: Callable[[str, str, frozenset[str]], object],
        should_suppress_pedal: Callable[[], bool] | None = None,
        platform_name: str | None = None,
    ):
        self.backend = backend
        self.get_hotkeys = get_hotkeys
        self.get_pedal_keys = get_pedal_keys
        self.on_hotkey = on_hotkey
        self.on_pedal_state = on_pedal_state
        self.on_note_event = on_note_event
        self.should_suppress_pedal = should_suppress_pedal or (lambda: True)
        self._windows = (
            os.name == "nt"
            if platform_name is None
            else str(platform_name).casefold() in {"nt", "windows"}
        )
        self._pressed: set[str] = set()
        # Left and right modifier keys are independent physical inputs. Keep
        # both identities so releasing one side cannot clear the other.
        self._held_modifier_keys: dict[tuple[str, object], str] = {}
        # Windows repeats key-down while a key is held; route only the first edge.
        self._held_physical_keys: set[tuple[str, object]] = set()
        # A filtered pedal key does not reach on_press/on_release. Keep the
        # original physical key-down so key-up is paired even if Shift changes.
        self._win32_pedal_down: dict[int, str] = {}
        self._held_key_state = KeyboardKeyState()
        self._suppressed_hotkey_releases: set[tuple[str, object]] = set()
        self._held_modifiers: dict[tuple[str, object], frozenset[str]] = {}

    @staticmethod
    def _special_key_name(key: Any) -> str | None:
        """Return a stable name for non-character keys such as F2."""
        name = getattr(key, "name", None)
        if isinstance(name, str) and name:
            return name.lower()
        rendered = str(key).strip().lower()
        if rendered.startswith("<key.") and rendered.endswith(">"):
            rendered = rendered[1:-1]
        if rendered.startswith("key."):
            candidate = rendered[4:]
            if candidate and candidate.replace("_", "").isalnum():
                return candidate
        return None

    def _active_modifiers(self) -> frozenset[str]:
        return frozenset(
            name for name in ("ctrl", "shift", "alt") if name in self._pressed
        )

    def _key_identity(self, key: Any) -> tuple[str, object]:
        virtual_key = getattr(key, "vk", None)
        try:
            if virtual_key is not None:
                return ("vk", int(virtual_key))
        except (TypeError, ValueError, OverflowError):
            pass

        name = self._special_key_name(key)
        if name:
            return ("name", name)
        character = getattr(key, "char", None)
        if character is None:
            # Some backends expose modifier/special key singletons without a
            # name or virtual-key code. Object identity still pairs down/up.
            return ("object", id(key))
        return ("char", character)

    def _normalized_key_char(self, key: Any) -> str | None:
        return normalize_keyboard_char(
            getattr(key, "char", None),
            getattr(key, "vk", None),
            shift_pressed=("shift" in self._pressed),
            windows=self._windows,
        )

    def _base_name(self, key: Any) -> str | None:
        name = self._special_key_name(key)
        if name:
            return name

        char = self._normalized_key_char(key)
        return char.lower() if char else None

    def _modifier_name(self, key: Any) -> str | None:
        key_enum = getattr(self.backend, "key", None)
        if key_enum is None:
            return None

        for modifier in ("ctrl", "alt", "shift"):
            for side in ("l", "r"):
                candidate = getattr(key_enum, f"{modifier}_{side}", None)
                if candidate is not None and key == candidate:
                    return modifier
        return None

    def _matched_hotkey(self, base: str) -> str | None:
        try:
            hotkeys = self.get_hotkeys()
        except Exception:
            logger.exception("Could not read configured hotkeys")
            return None

        for action, combo in hotkeys.items():
            if not isinstance(combo, str) or not combo.strip():
                continue
            # Keep runtime parsing identical to HotkeyStore.hotkey_identity:
            # whitespace and repeated separators must not change dispatch.
            combo_parts = [
                part.strip().lower()
                for part in combo.split("+")
                if part.strip()
            ]
            if not combo_parts:
                continue
            main = combo_parts[-1]
            required = {
                "ctrl": "ctrl" in combo_parts,
                "alt": "alt" in combo_parts,
                "shift": "shift" in combo_parts,
            }
            if main != base:
                continue
            if any(required[name] != (name in self._pressed) for name in required):
                continue
            return str(action)
        return None

    def on_press(self, key: Any) -> None:
        """Consume one physical key-down edge."""
        try:
            modifier = self._modifier_name(key)
            if modifier:
                identity = self._key_identity(key)
                self._held_modifier_keys[identity] = modifier
                self._pressed.add(modifier)
                return

            key_char = self._normalized_key_char(key)
            base = self._base_name(key)
            if base is None:
                return

            identity = self._key_identity(key)
            if identity in self._held_physical_keys:
                return
            self._held_physical_keys.add(identity)
            self._held_key_state.press(identity, key_char, base)
            self._held_modifiers[identity] = self._active_modifiers()
            self._pressed.add(base)
            matched_action = self._matched_hotkey(base)
            if matched_action is not None:
                # A hotkey may be bound to a normal piano character. Its key-up
                # must not leak into recording as an orphan note-release event.
                self._suppressed_hotkey_releases.add(identity)
                self.on_hotkey(matched_action)
            elif key_char is not None and key_char in set(self.get_pedal_keys()):
                self.on_pedal_state(True)
            elif key_char is not None and len(key_char) == 1 and is_valid_key(key_char):
                self.on_note_event(key_char, "press", self._held_modifiers.get(identity, self._active_modifiers()))
        except Exception:
            logger.exception("Keyboard input on_press callback failed")

    def on_release(self, key: Any) -> None:
        """Consume one physical key-up edge, pairing it with the original key-down."""
        try:
            modifier = self._modifier_name(key)
            if modifier:
                identity = self._key_identity(key)
                self._held_modifier_keys.pop(identity, None)
                if modifier not in self._held_modifier_keys.values():
                    self._pressed.discard(modifier)
                return

            identity = self._key_identity(key)
            self._held_physical_keys.discard(identity)
            stored_key = self._held_key_state.release(identity)
            stored_modifiers = self._held_modifiers.pop(identity, self._active_modifiers())
            if stored_key is None:
                key_char = self._normalized_key_char(key)
                base = self._base_name(key)
            else:
                key_char, base = stored_key

            if base:
                self._pressed.discard(base)

            if identity in self._suppressed_hotkey_releases:
                self._suppressed_hotkey_releases.discard(identity)
                return

            if key_char is not None and key_char in set(self.get_pedal_keys()):
                self.on_pedal_state(False)
            elif key_char is not None and len(key_char) == 1 and is_valid_key(key_char):
                self.on_note_event(key_char, "release", stored_modifiers)
        except Exception:
            logger.exception("Keyboard input on_release callback failed")

    @staticmethod
    def _windows_virtual_key_for_character(character: str) -> int | None:
        """Map one configured QWERTY note/pedal character to its physical VK."""
        if not isinstance(character, str) or len(character) != 1:
            return None
        base = SHIFT_SYMBOL_MAP.get(character, character)
        if len(base) != 1:
            return None
        if base.isalpha() and base.isascii():
            return ord(base.upper())
        if base.isdigit():
            return ord(base)
        for virtual_key, mapped_character in _WINDOWS_VK_BASE_CHARS.items():
            if mapped_character == base:
                return int(virtual_key)
        return None

    def win32_event_filter(self, message: int, data: Any) -> bool:
        """Consume physical pedal edges before Windows forwards them to games.

        Return True for a pedal edge that must be suppressed system-wide. Injected
        keystrokes are deliberately ignored so AstraKeys can still play a song
        containing the same character as a configured pedal key.
        """
        if not self._windows:
            return False
        try:
            flags = int(getattr(data, "flags", 0) or 0)
            if flags & 0x12:  # LLKHF_LOWER_IL_INJECTED | LLKHF_INJECTED
                return False
            virtual_key = int(data.vkCode)
            key_down = int(message) in {0x0100, 0x0104}  # WM_KEYDOWN / WM_SYSKEYDOWN
            key_up = int(message) in {0x0101, 0x0105}  # WM_KEYUP / WM_SYSKEYUP
            if not key_down and not key_up:
                return False

            if key_down:
                # A configured pedal is a physical key, not a shifted text
                # character. Match by its base VK so holding Shift cannot turn
                # the pedal into a piano note or make the watchdog miss it.
                character = next(
                    (
                        candidate
                        for candidate in self.get_pedal_keys()
                        if self._windows_virtual_key_for_character(candidate)
                        == virtual_key
                    ),
                    None,
                )
                if character is None:
                    return False
                # Preserve the existing hotkey precedence for overlapping bindings.
                if self._matched_hotkey(str(character).lower()) is not None:
                    return False
                # Avoid enumerating all Windows windows for every ordinary
                # keystroke. Check focus/playback only for a configured pedal key.
                if not self.should_suppress_pedal():
                    return False
                self._win32_pedal_down[virtual_key] = character
                self.on_pedal_state(True)
                return True

            # Use the key-down character, not the modifier state at key-up.
            if self._win32_pedal_down.pop(virtual_key, None) is None:
                return False
            self.on_pedal_state(False)
            return True
        except Exception:
            logger.exception("Could not filter a Windows pedal key event")
            return False

    def run(self) -> bool:
        """Start the injected listener and return False when it is unavailable."""
        try:
            listen_kwargs = {
                "on_press": self.on_press,
                "on_release": self.on_release,
            }
            if (
                self._windows
                and getattr(self.backend, "supports_selective_suppression", False)
            ):
                listen_kwargs["win32_event_filter"] = self.win32_event_filter
            return bool(self.backend.listen(**listen_kwargs))
        except Exception as exc:  # noqa: BLE001 - OS permission errors vary by platform
            logger.error("Listener failed: %s", exc)
            return False
