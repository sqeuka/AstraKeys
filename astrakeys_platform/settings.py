"""Thread-safe persistence for the shared AstraKeys application settings file."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path
from threading import RLock
from typing import Any

from astrakeys_core.recordings import atomic_write_json

logger = logging.getLogger("AstraKeys.settings")


class SettingsStore:
    """Read and atomically update one JSON settings object.

    Updates merge under a process-local lock, so independent consumers such as
    the translator and playback bot do not overwrite each other's fields.
    """

    def __init__(self, file_path: str | Path):
        self.path = Path(file_path)
        self._lock = RLock()

    def _read_unlocked(self) -> dict[str, Any]:
        try:
            with self.path.open("r", encoding="utf-8") as source:
                data = json.load(source)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("Could not read settings file %s: %s", self.path, exc)
            return {}

        if not isinstance(data, dict):
            logger.warning("Ignoring non-object settings file: %s", self.path)
            return {}
        return data

    def load(self) -> dict[str, Any]:
        """Return the current settings object, or an empty mapping if unavailable."""
        with self._lock:
            return self._read_unlocked()

    def save(self, values: Mapping[str, Any]) -> dict[str, Any]:
        """Atomically replace all settings with values."""
        if not isinstance(values, Mapping):
            raise TypeError("Settings values must be a mapping.")
        data = dict(values)
        with self._lock:
            atomic_write_json(self.path, data)
        return data

    def update(
        self,
        values: Mapping[str, Any],
        *,
        remove: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Merge fields into the current settings and optionally remove old keys."""
        if not isinstance(values, Mapping):
            raise TypeError("Settings updates must be a mapping.")
        keys_to_remove = tuple(remove)
        if any(not isinstance(key, str) for key in keys_to_remove):
            raise TypeError("Removed settings keys must be strings.")

        with self._lock:
            current = self._read_unlocked()
            current.update(values)
            for key in keys_to_remove:
                current.pop(key, None)
            atomic_write_json(self.path, current)
            return current


@lru_cache(maxsize=16)
def _cached_store(normalized_path: str) -> SettingsStore:
    return SettingsStore(normalized_path)


def get_settings_store(file_path: str | Path) -> SettingsStore:
    """Return one shared store instance for the normalized settings path."""
    normalized_path = str(Path(file_path).expanduser().resolve())
    return _cached_store(normalized_path)
