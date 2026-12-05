"""Persistence for user-configurable AstraKeys keyboard shortcuts."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from astrakeys_core.recordings import atomic_write_json

logger = logging.getLogger("AstraKeys.hotkeys")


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
            result.update(
                (key, value)
                for key, value in data.items()
                if key in self.defaults
            )
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("Could not load hotkey settings %s: %s", self.path, exc)
        return result

    def save(self, shortcuts: Mapping[str, Any]) -> bool:
        """Atomically persist the given shortcut mapping."""
        if not isinstance(shortcuts, Mapping):
            raise TypeError("Hotkey settings must be a mapping.")
        try:
            atomic_write_json(self.path, dict(shortcuts))
            return True
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Could not save hotkey settings %s: %s", self.path, exc)
            return False
