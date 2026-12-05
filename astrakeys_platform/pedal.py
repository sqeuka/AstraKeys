"""Persistence for user-configurable physical pedal keys."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from pathlib import Path

from astrakeys_core.recordings import atomic_write_json

logger = logging.getLogger("AstraKeys.pedal")


class PedalStore:
    """Load a pedal-key set and atomically save its deterministic JSON list."""

    def __init__(
        self,
        file_path: str | Path,
        default_keys: Iterable[str] = ("-", "=", "[", "]"),
    ):
        self.path = Path(file_path)
        self.default_keys = self._normalize(default_keys)

    @staticmethod
    def _normalize(keys: Iterable[str]) -> set[str]:
        if isinstance(keys, (str, bytes)):
            raise TypeError("Pedal keys must be an iterable of one-character strings.")
        result = set()
        for key in keys:
            if not isinstance(key, str):
                raise TypeError("Every pedal key must be a string.")
            if len(key) != 1:
                raise ValueError("Every pedal key must contain exactly one character.")
            result.add(key)
        return result

    def load(self) -> set[str]:
        try:
            with self.path.open("r", encoding="utf-8") as source:
                data = json.load(source)
        except FileNotFoundError:
            return set(self.default_keys)
        except (OSError, ValueError) as exc:
            logger.warning("Could not load pedal settings %s: %s", self.path, exc)
            return set(self.default_keys)

        if not isinstance(data, list):
            logger.warning("Ignoring non-list pedal settings: %s", self.path)
            return set(self.default_keys)

        keys = {key for key in data if isinstance(key, str) and len(key) == 1}
        return keys or set(self.default_keys)

    def save(self, pedal_keys: Iterable[str]) -> bool:
        keys = self._normalize(pedal_keys)
        try:
            atomic_write_json(self.path, sorted(keys))
            return True
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Could not save pedal settings %s: %s", self.path, exc)
            return False
