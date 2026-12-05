"""Centralized filesystem layout for AstraKeys desktop applications.

Resolving an :class:`AppPaths` is side-effect free. Directory creation and
legacy-data migration happen only when the application bootstrap requests them.
"""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from astrakeys_core.paths import user_data_dir

logger = logging.getLogger("AstraKeys.paths")


LEGACY_DATA_ITEMS = (
    "astrakeys.log",
    "playlist.json",
    "app_settings.json",
    "pedal_settings.json",
    "recordings_index.json",
    "overlay_settings.json",
    "window_state.json",
    "draft.txt",
    "hotkeys.json",
    "play_history.json",
    "song_profiles.json",
    "recordings",
    "backups",
)


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Resolved paths shared by the GUI, converter and persistence services."""

    app_dir: Path
    source_dir: Path
    data_dir: Path

    @classmethod
    def resolve(
        cls,
        app_dir: str | os.PathLike[str],
        *,
        source_dir: str | os.PathLike[str] | None = None,
        app_name: str = "AstraKeys",
        data_dir: str | os.PathLike[str] | None = None,
        system: str | None = None,
        home: str | os.PathLike[str] | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> AppPaths:
        """Resolve the installation, source and per-user data locations."""
        application_dir = Path(app_dir).expanduser().resolve()
        source_path = Path(source_dir or app_dir).expanduser().resolve()
        user_data_path = (
            Path(data_dir).expanduser()
            if data_dir is not None
            else user_data_dir(
                app_name,
                system=system,
                home=home,
                environ=environ,
            )
        )
        return cls(
            app_dir=application_dir,
            source_dir=source_path,
            data_dir=user_data_path,
        )

    def ensure_data_dir(self) -> AppPaths:
        """Create the user-data directory, falling back beside the app if needed."""
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            return self
        except OSError as primary_error:
            fallback = self.app_dir / "data"
            try:
                fallback.mkdir(parents=True, exist_ok=True)
            except OSError:
                logger.exception(
                    "Could not create either user-data directory (%s) or fallback (%s).",
                    self.data_dir,
                    fallback,
                )
                raise primary_error
            logger.warning(
                "Using fallback data directory %s after %s failed: %s",
                fallback,
                self.data_dir,
                primary_error,
            )
            return replace(self, data_dir=fallback)

    def migrate_legacy_data(self) -> None:
        """Copy legacy files without deleting or overwriting the originals."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        for item in LEGACY_DATA_ITEMS:
            source = self.app_dir / item
            destination = self.data_dir / item
            if os.path.normcase(str(source)) == os.path.normcase(str(destination)):
                continue
            if destination.exists() or not source.exists():
                continue
            try:
                if source.is_dir():
                    shutil.copytree(source, destination)
                else:
                    shutil.copy2(source, destination)
            except OSError:
                logger.exception("Could not migrate legacy AstraKeys data: %s", item)

    @property
    def log_file(self) -> Path:
        return self.data_dir / "astrakeys.log"

    @property
    def playlist_file(self) -> Path:
        return self.data_dir / "playlist.json"

    @property
    def settings_file(self) -> Path:
        return self.data_dir / "app_settings.json"

    @property
    def pedal_file(self) -> Path:
        return self.data_dir / "pedal_settings.json"

    @property
    def recordings_index_file(self) -> Path:
        return self.data_dir / "recordings_index.json"

    @property
    def overlay_file(self) -> Path:
        return self.data_dir / "overlay_settings.json"

    @property
    def window_file(self) -> Path:
        return self.data_dir / "window_state.json"

    @property
    def draft_file(self) -> Path:
        return self.data_dir / "draft.txt"

    @property
    def hotkeys_file(self) -> Path:
        return self.data_dir / "hotkeys.json"

    @property
    def history_file(self) -> Path:
        return self.data_dir / "play_history.json"

    @property
    def song_profiles_file(self) -> Path:
        return self.data_dir / "song_profiles.json"

    @property
    def recordings_dir(self) -> Path:
        return self.data_dir / "recordings"

    @property
    def backup_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def bundled_playlist_file(self) -> Path:
        return self.source_dir / "assets" / "bundled_playlist.json.gz"
