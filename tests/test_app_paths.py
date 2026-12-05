from __future__ import annotations

from astrakeys_platform.paths import AppPaths


def test_resolve_is_side_effect_free_and_exposes_all_application_paths(tmp_path):
    app_dir = tmp_path / "install"
    source_dir = tmp_path / "source"
    data_dir = tmp_path / "user-data"

    paths = AppPaths.resolve(
        app_dir,
        source_dir=source_dir,
        data_dir=data_dir,
    )

    assert paths.app_dir == app_dir
    assert paths.source_dir == source_dir
    assert paths.data_dir == data_dir
    assert paths.log_file == data_dir / "astrakeys.log"
    assert paths.settings_file == data_dir / "app_settings.json"
    assert paths.recordings_dir == data_dir / "recordings"
    assert paths.backup_dir == data_dir / "backups"
    assert paths.bundled_playlist_file == (
        source_dir / "assets" / "bundled_playlist.json.gz"
    )
    assert not app_dir.exists()
    assert not source_dir.exists()
    assert not data_dir.exists()


def test_ensure_data_dir_creates_the_resolved_user_directory(tmp_path):
    data_dir = tmp_path / "user-data"
    paths = AppPaths.resolve(tmp_path / "install", data_dir=data_dir)

    initialized = paths.ensure_data_dir()

    assert initialized is paths
    assert data_dir.is_dir()


def test_ensure_data_dir_uses_installation_fallback_when_primary_is_blocked(
    tmp_path,
):
    app_dir = tmp_path / "install"
    app_dir.mkdir()
    blocked_data_dir = tmp_path / "not-a-directory"
    blocked_data_dir.write_text("blocked", encoding="utf-8")
    paths = AppPaths.resolve(app_dir, data_dir=blocked_data_dir)

    initialized = paths.ensure_data_dir()

    assert initialized.data_dir == app_dir / "data"
    assert initialized.data_dir.is_dir()
    assert paths.data_dir == blocked_data_dir


def test_migrate_legacy_data_copies_files_and_folders_without_overwriting(
    tmp_path,
):
    app_dir = tmp_path / "install"
    data_dir = tmp_path / "user-data"
    app_dir.mkdir()
    data_dir.mkdir()
    (app_dir / "app_settings.json").write_text(
        '{"lang": "en"}', encoding="utf-8"
    )
    (app_dir / "recordings").mkdir()
    (app_dir / "recordings" / "take.json").write_text(
        '{"events": []}', encoding="utf-8"
    )
    (app_dir / "playlist.json").write_text("legacy", encoding="utf-8")
    (data_dir / "playlist.json").write_text("current", encoding="utf-8")
    paths = AppPaths.resolve(app_dir, data_dir=data_dir)

    paths.migrate_legacy_data()

    assert (data_dir / "app_settings.json").read_text(encoding="utf-8") == (
        '{"lang": "en"}'
    )
    assert (
        data_dir / "recordings" / "take.json"
    ).read_text(encoding="utf-8") == '{"events": []}'
    assert (data_dir / "playlist.json").read_text(encoding="utf-8") == "current"
    assert (app_dir / "app_settings.json").is_file()
    assert (app_dir / "recordings" / "take.json").is_file()
