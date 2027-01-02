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
        # timestamps remain stable for callers/tests. Atomic no-overwrite
        # publication below also protects concurrent backup calls.
        stamp = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.error(
                "Could not prepare playlist backup in %s: %s",
                self.backup_dir,
                exc,
            )
            return None

        temporary_path: Path | None = None
        try:
            # Stage a complete snapshot in the destination directory. A hard
            # link publishes the finished file only if its name is still free.
            with tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=".playlist-backup-",
                suffix=".tmp",
                dir=self.backup_dir,
                delete=False,
            ) as handle:
                temporary_path = Path(handle.name)
            shutil.copy2(source, temporary_path)
            destination = self._publish_without_overwrite(temporary_path, stamp)
            try:
                temporary_path.unlink()
                temporary_path = None
            except OSError as exc:
                logger.warning(
                    "Could not remove staged playlist backup %s: %s",
                    temporary_path,
                    exc,
                )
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

    def _publish_without_overwrite(self, staged_path: Path, timestamp: str) -> Path:
        """Atomically publish a complete snapshot under a unique timestamp name.

        os.link() either creates the new directory entry or fails if another
        writer has already claimed it. The retry loop removes the
        check-then-replace race without exposing a partial JSON file.
        """
        for suffix in range(1_000_000):
            suffix_text = "" if suffix == 0 else f"_{suffix:03d}"
            candidate = self.backup_dir / f"playlist_{timestamp}{suffix_text}.json"
            try:
                os.link(staged_path, candidate)
            except FileExistsError:
                continue
            return candidate
        raise OSError("Could not allocate a unique playlist backup name.")
