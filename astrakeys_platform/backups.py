"""Filesystem backup and retention helpers for user playlists."""

from __future__ import annotations

import logging
import shutil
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

        stamp = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S")
        destination = self.backup_dir / f"playlist_{stamp}.json"
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
        except OSError as exc:
            logger.error("Could not back up playlist %s: %s", source, exc)
            return None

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
                    logger.warning("Could not remove stale playlist backup %s: %s", stale, exc)
        except OSError as exc:
            logger.warning("Could not rotate playlist backups in %s: %s", self.backup_dir, exc)

        return destination
