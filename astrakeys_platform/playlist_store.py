"""Local playlist persistence for AstraKeys desktop editions."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from astrakeys_core.recordings import atomic_write_json

logger = logging.getLogger("AstraKeys.playlist_store")


class PlaylistStore:
    """Load and atomically save the user's local playlist JSON file."""

    def __init__(self, file_path: str | Path):
        self.path = Path(file_path)

    def load(self) -> list[dict[str, Any]] | None:
        """Return valid playlist entries, or None when no usable file exists.

        None deliberately distinguishes a missing/corrupt file from an empty
        playlist so legacy GUI startup does not accidentally clear a fallback
        playlist before deciding whether to create the local file.
        """
        if not self.path.is_file():
            return None

        try:
            with self.path.open("r", encoding="utf-8") as source:
                data = json.load(source)
        except (OSError, ValueError) as exc:
            logger.warning("Could not load playlist %s: %s", self.path, exc)
            return None

        if not isinstance(data, list):
            logger.warning("Ignoring playlist with a non-list root: %s", self.path)
            return None

        return [entry for entry in data if isinstance(entry, dict)]

    def save(self, songs: Iterable[tuple[str, str]]) -> bool:
        """Persist songs using the established name/content JSON schema."""
        try:
            data = [
                {"name": name, "content": content}
                for name, content in songs
            ]
            atomic_write_json(self.path, data)
            return True
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Could not save playlist %s: %s", self.path, exc)
            return False
