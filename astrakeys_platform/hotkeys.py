"""Persistence for user-configurable AstraKeys keyboard shortcuts."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from astrakeys_core.recordings import atomic_write_json

logger = logging.getLogger("AstraKeys.hotkeys")


def hotkey_identity(value: object) -> tuple[frozenset[str], str] | None:
    """Return a case/order-independent identity for a configured shortcut."""
    if not isinstance(value, str) or not value.strip():
        return None
    # Runtime dispatch ignores empty tokens and treats surrounding whitespace
    # as insignificant. Mirror that behavior here so malformed separators
    # cannot bypass duplicate detection.
    parts = [part.strip().lower() for part in value.split("+")]
    parts = [part for part in parts if part]
    if not parts:
        return None
    # The runtime recognizes only these three modifiers and ignores unknown
    # intermediate tokens. Normalize identities the same way so adding an
    # unsupported token cannot disguise a duplicate binding.
    modifiers = frozenset(
        part for part in parts[:-1] if part in {"ctrl", "alt", "shift"}
    )
    return modifiers, parts[-1]


def find_hotkey_conflict(
    shortcuts: Mapping[str, Any],
) -> tuple[str, str, str] | None:
    """Return (first action, conflicting action, combo) for duplicate bindings."""
    seen: dict[tuple[frozenset[str], str], tuple[str, str]] = {}
    for action, value in shortcuts.items():
        identity = hotkey_identity(value)
        if identity is None:
            continue
        previous = seen.get(identity)
        if previous is not None:
            first_action, _original_combo = previous
            return first_action, str(action), str(value)
        seen[identity] = (str(action), str(value))
    return None


class HotkeyStore:
    """Load only supported shortcut names and save mappings atomically."""

    def __init__(
        self,
        file_path: str | Path,
        defaults: Mapping[str, Any],
    ):
        self.path = Path(file_path)
        self.defaults = dict(defaults)

    def load(self) -> dict[str, Any]:
        """Merge persisted shortcuts over defaults, ignoring unknown names."""
        result = dict(self.defaults)
        try:
            with self.path.open("r", encoding="utf-8") as source:
                data = json.load(source)
            if not isinstance(data, dict):
                raise TypeError("Hotkey settings must contain a JSON object.")
            invalid_values = [
                key
                for key, value in data.items()
                if key in self.defaults and not isinstance(value, str)
            ]
            if invalid_values:
                logger.warning(
                    "Ignoring non-string saved hotkey values for %s",
                    ", ".join(sorted(str(key) for key in invalid_values)),
                )
            result.update(
                (key, value)
                for key, value in data.items()
                if key in self.defaults and isinstance(value, str)
            )
            conflict = find_hotkey_conflict(result)
            if conflict is not None:
                first_action, second_action, combo = conflict
                logger.warning(
                    "Duplicate shortcut %r is assigned to %s and %s; "
                    "restoring default hotkeys",
                    combo,
                    first_action,
                    second_action,
                )
                return dict(self.defaults)
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("Could not load hotkey settings %s: %s", self.path, exc)
        return result

    def save(self, shortcuts: Mapping[str, Any]) -> bool:
        """Atomically persist the given shortcut mapping."""
        if not isinstance(shortcuts, Mapping):
            raise TypeError("Hotkey settings must be a mapping.")
        if any(not isinstance(value, str) for value in shortcuts.values()):
            raise TypeError("Every hotkey binding must be a string.")
        conflict = find_hotkey_conflict(shortcuts)
        if conflict is not None:
            logger.error(
                "Refusing to save duplicate shortcut %r assigned to %s and %s",
                conflict[2],
                conflict[0],
                conflict[1],
            )
            return False
        try:
            atomic_write_json(self.path, dict(shortcuts))
            return True
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Could not save hotkey settings %s: %s", self.path, exc)
            return False
