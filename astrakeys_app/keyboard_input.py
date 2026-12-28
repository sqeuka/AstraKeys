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
        platform_name: str | None = None,
    ):
        self.backend = backend
        self.get_hotkeys = get_hotkeys
        self.get_pedal_keys = get_pedal_keys
        self.on_hotkey = on_hotkey
        self.on_pedal_state = on_pedal_state
        self.on_note_event = on_note_event
        self._windows = (os.name == "nt") if platform_name is None else platform_name == "nt"
        self._pressed: set[str] = set()
        # Left and right modifier keys are independent physical keys. Keep
        # both identities so releasing one side does not clear the other.
        self._held_modifier_keys: dict[str, set[tuple[str, object]]] = {}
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
        return ("char", getattr(key, "char", None))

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
            combo_parts = combo.lower().split("+")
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
                self._held_modifier_keys.setdefault(modifier, set()).add(identity)
                self._pressed.add(modifier)
                return

            key_char = self._normalized_key_char(key)
            base = self._base_name(key)
            if base is None:
                return

            identity = self._key_identity(key)
            # Windows sends repeated WM_KEYDOWN events while a key is held.
            # A repeated edge must not retrigger a note, pedal, or hotkey.
            if identity in self._held_modifiers or identity in self._suppressed_hotkey_releases:
                return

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
                held_keys = self._held_modifier_keys.get(modifier)
                if held_keys is not None:
                    held_keys.discard(identity)
                    if not held_keys:
                        self._held_modifier_keys.pop(modifier, None)
                        self._pressed.discard(modifier)
                else:
                    # Recover safely from an unmatched key-up event.
                    self._pressed.discard(modifier)
                return

            identity = self._key_identity(key)
            stored_key = self._held_key_state.release(identity)
            stored_modifiers = self._held_modifiers.pop(identity, None)
            if stored_key is None:
                # A key-up without its matching key-down must not be
                # re-normalized into an orphan note-release or pedal edge.
                self._suppressed_hotkey_releases.discard(identity)
                return
            key_char, base = stored_key
            if stored_modifiers is None:
                stored_modifiers = self._active_modifiers()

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

    def run(self) -> bool:
        """Start the injected listener and return False when it is unavailable."""
        try:
            return bool(
                self.backend.listen(
                    on_press=self.on_press,
                    on_release=self.on_release,
                )
            )
        except Exception as exc:  # noqa: BLE001 - OS permission errors vary by platform
            logger.error("Listener failed: %s", exc)
            return False
