"""Thread-safe persistence for the shared AstraKeys application settings file."""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Iterable, Mapping
from datetime import datetime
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
        self._recovery_blocked = False
        self._corrupt_backup_created = False

    def _backup_corrupt_file_unlocked(self) -> bool:
        """Preserve unreadable settings before allowing recovery writes."""
        if self._corrupt_backup_created:
            self._recovery_blocked = False
            return True
        if not self.path.is_file():
            self._recovery_blocked = True
            return False

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup = self.path.with_name(
            f"{self.path.name}.corrupt-{timestamp}.bak"
        )
        try:
            shutil.copy2(self.path, backup)
        except OSError:
            self._recovery_blocked = True
            logger.exception(
                "Could not back up unreadable settings file %s",
                self.path,
            )
            return False

        self._corrupt_backup_created = True
        self._recovery_blocked = False
        logger.warning("Backed up unreadable settings file to %s", backup)
        return True

    def _read_unlocked(self) -> dict[str, Any]:
        try:
            with self.path.open("r", encoding="utf-8") as source:
                data = json.load(source)
        except FileNotFoundError:
            self._recovery_blocked = False
            self._corrupt_backup_created = False
            return {}
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            self._backup_corrupt_file_unlocked()
            logger.warning(
                "Settings file %s contains unreadable JSON: %s",
                self.path,
                exc,
            )
            return {}
        except OSError as exc:
            # A permission or device error is not proof of corruption.
            # Block writes because the current bytes cannot be backed up safely.
            self._recovery_blocked = True
            logger.warning("Could not read settings file %s: %s", self.path, exc)
            return {}

        if not isinstance(data, dict):
            self._backup_corrupt_file_unlocked()
            logger.warning("Ignoring non-object settings file: %s", self.path)
            return {}

        self._recovery_blocked = False
        self._corrupt_backup_created = False
        return data

    def load(self) -> dict[str, Any]:
        """Return settings or defaults while preserving unreadable source files."""
        with self._lock:
            return self._read_unlocked()

    def save(self, values: Mapping[str, Any]) -> dict[str, Any]:
        """Atomically replace settings after protecting any unreadable source."""
        if not isinstance(values, Mapping):
            raise TypeError("Settings values must be a mapping.")
        data = dict(values)
        with self._lock:
            # Also inspect on direct save(), not only update(), so replacing a
            # corrupt file always creates a recoverable backup first.
            if self.path.exists():
                self._read_unlocked()
            if self._recovery_blocked:
                raise RuntimeError(
                    "Settings were not saved because the existing file could "
                    "not be backed up safely."
                )
            atomic_write_json(self.path, data)
            self._corrupt_backup_created = False
        return data

    def update(
        self,
        values: Mapping[str, Any],
        *,
        remove: Iterable[str] = (),
    ) -> dict[str, Any]:
        """Merge fields without overwriting an unreadable source file."""
        if not isinstance(values, Mapping):
            raise TypeError("Settings updates must be a mapping.")
        keys_to_remove = tuple(remove)
        if any(not isinstance(key, str) for key in keys_to_remove):
            raise TypeError("Removed settings keys must be strings.")

        with self._lock:
            current = self._read_unlocked()
            if self._recovery_blocked:
                raise RuntimeError(
                    "Settings update was blocked because the original file "
                    "could not be backed up safely."
                )
            current.update(values)
            for key in keys_to_remove:
                current.pop(key, None)
            atomic_write_json(self.path, current)
            self._corrupt_backup_created = False
            return current


@lru_cache(maxsize=16)
def _cached_store(normalized_path: str) -> SettingsStore:
    return SettingsStore(normalized_path)


def get_settings_store(file_path: str | Path) -> SettingsStore:
    """Return one shared store instance for the normalized settings path."""
    normalized_path = str(Path(file_path).expanduser().resolve())
    return _cached_store(normalized_path)
