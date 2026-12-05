"""Persistence for small application-owned text and JSON data files."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from astrakeys_core.recordings import atomic_write_json

logger = logging.getLogger("AstraKeys.local_state")


class DraftStore:
    """Persist the editor's last draft, deleting the file when it is empty."""

    def __init__(self, file_path: str | Path):
        self.path = Path(file_path)

    def load(self) -> str:
        try:
            return self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""
        except (OSError, UnicodeError) as exc:
            logger.warning("Could not load draft %s: %s", self.path, exc)
            return ""

    def save(self, text: str) -> bool:
        if not isinstance(text, str):
            raise TypeError("Draft content must be text.")

        if not text.strip():
            try:
                self.path.unlink(missing_ok=True)
                return True
            except OSError as exc:
                logger.error("Could not remove draft %s: %s", self.path, exc)
                return False

        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                dir=self.path.parent,
            )
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            return True
        except OSError as exc:
            logger.error("Could not save draft %s: %s", self.path, exc)
            return False
        finally:
            if temporary and os.path.exists(temporary):
                try:
                    os.remove(temporary)
                except OSError:
                    logger.warning("Could not remove temporary draft file %s", temporary)


class PlaybackHistoryStore:
    """Read and atomically save the bounded playback history list."""

    MAX_ENTRIES = 500

    def __init__(self, file_path: str | Path):
        self.path = Path(file_path)

    def load(self) -> list[Any]:
        try:
            with self.path.open("r", encoding="utf-8") as source:
                data = json.load(source)
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as exc:
            logger.warning("Could not load playback history %s: %s", self.path, exc)
            return []

        if isinstance(data, list):
            return data
        logger.warning("Ignoring non-list playback history: %s", self.path)
        return []

    def save(self, history: list[Any]) -> bool:
        if not isinstance(history, list):
            raise TypeError("Playback history must be a list.")
        try:
            atomic_write_json(self.path, history[-self.MAX_ENTRIES :])
            return True
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Could not save playback history %s: %s", self.path, exc)
            return False


class SongProfileStore:
    """Persist per-song profiles and migrate the removed transpose field."""

    def __init__(self, file_path: str | Path):
        self.path = Path(file_path)

    def load(self) -> dict[str, Any]:
        try:
            with self.path.open("r", encoding="utf-8") as source:
                profiles = json.load(source)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("Could not load song profiles %s: %s", self.path, exc)
            return {}

        if not isinstance(profiles, dict):
            logger.warning("Ignoring non-object song profiles: %s", self.path)
            return {}

        changed = False
        for profile in profiles.values():
            if isinstance(profile, dict) and "transpose" in profile:
                profile.pop("transpose", None)
                changed = True
        if changed:
            self.save(profiles)
        return profiles

    def save(self, profiles: Mapping[str, Any]) -> bool:
        if not isinstance(profiles, Mapping):
            raise TypeError("Song profiles must be a mapping.")
        try:
            atomic_write_json(self.path, dict(profiles))
            return True
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Could not save song profiles %s: %s", self.path, exc)
            return False
