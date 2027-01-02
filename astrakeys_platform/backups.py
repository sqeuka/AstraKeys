"""Filesystem backup and retention helpers for user playlists."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("AstraKeys.backups")


class PlaylistBackupStore:
    """Create timestamped playlist backups and retain only the newest files."""

    def __init__(self, backup_dir: str | Path, *, retain: int = 20):
        if retain < 1:
            raise ValueError("At least one playlist backup must be retained.")
        self.backup_dir = Path(backup_dir)
        self.retain = retain

    def backup(
        self,
        source_path: str | Path,
        *,
        timestamp: str | None = None,
    ) -> Path | None:
        source = Path(source_path)
        if not source.is_file():
            return None

        # Microseconds avoid the common same-second overwrite case. Explicit
        # timestamps remain stable for callers/tests, with suffixes providing
        # collision safety when more than one snapshot shares that timestamp.
        stamp = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            destination = self._available_destination(stamp)
        except OSError as exc:
            logger.error(
                "Could not prepare playlist backup in %s: %s",
                self.backup_dir,
                exc,
            )
            return None

        temporary_path: Path | None = None
        try:
            # Stage the snapshot in the destination directory, then publish it
            # with one rename so readers never observe a partially copied JSON.
            with tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=".playlist-backup-",
                suffix=".tmp",
                dir=self.backup_dir,
                delete=False,
            ) as handle:
                temporary_path = Path(handle.name)
            shutil.copy2(source, temporary_path)
            os.replace(temporary_path, destination)
            temporary_path = None
        except OSError as exc:
            logger.error("Could not back up playlist %s: %s", source, exc)
            return None
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except OSError as exc:
                    logger.warning(
                        "Could not remove temporary playlist backup %s: %s",
                        temporary_path,
                        exc,
                    )

        try:
            backups = sorted(
                path
                for path in self.backup_dir.glob("playlist_*")
                if path.is_file()
            )
            for stale in backups[:-self.retain]:
                try:
                    stale.unlink()
                except OSError as exc:
                    logger.warning(
                        "Could not remove stale playlist backup %s: %s",
                        stale,
                        exc,
                    )
        except OSError as exc:
            logger.warning(
                "Could not rotate playlist backups in %s: %s",
                self.backup_dir,
                exc,
            )

        return destination

    def _available_destination(self, timestamp: str) -> Path:
        """Return a non-existing backup path, suffixing repeated timestamps."""
        base = self.backup_dir / f"playlist_{timestamp}.json"
        if not base.exists():
            return base

        suffix = 1
        while True:
            candidate = self.backup_dir / f"playlist_{timestamp}_{suffix:03d}.json"
            if not candidate.exists():
                return candidate
            suffix += 1
