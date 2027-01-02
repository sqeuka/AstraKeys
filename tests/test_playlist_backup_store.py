from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from astrakeys_platform.backups import PlaylistBackupStore


def test_backup_store_does_not_create_directory_when_source_is_missing(tmp_path):
    backup_dir = tmp_path / "backups"
    store = PlaylistBackupStore(backup_dir)

    assert store.backup(tmp_path / "missing.json") is None
    assert not backup_dir.exists()


def test_backup_store_copies_playlist_and_retains_newest_files(tmp_path):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    source = tmp_path / "playlist.json"
    source.write_text('{"songs": []}', encoding="utf-8")
    for index in range(22):
        name = f"playlist_20261205_{index:06d}.json"
        (backup_dir / name).write_text(str(index), encoding="utf-8")

    store = PlaylistBackupStore(backup_dir, retain=20)
    result = store.backup(source, timestamp="20261205_000022")

    assert result == backup_dir / "playlist_20261205_000022.json"
    assert result.read_text(encoding="utf-8") == '{"songs": []}'
    retained = sorted(path.name for path in backup_dir.glob("playlist_*.json"))
    assert len(retained) == 20
    assert retained[0] == "playlist_20261205_000003.json"
    assert retained[-1] == "playlist_20261205_000022.json"


def test_backup_store_rejects_zero_or_negative_retention(tmp_path):
    try:
        PlaylistBackupStore(tmp_path, retain=0)
    except ValueError:
        pass
    else:
        raise AssertionError("zero retention must be rejected")


def test_backup_store_does_not_overwrite_repeated_explicit_timestamps(tmp_path):
    backup_dir = tmp_path / "backups"
    source = tmp_path / "playlist.json"
    store = PlaylistBackupStore(backup_dir, retain=20)
    stamp = "20261228_153000"

    source.write_text('{"songs": ["first"]}', encoding="utf-8")
    first = store.backup(source, timestamp=stamp)
    source.write_text('{"songs": ["second"]}', encoding="utf-8")
    second = store.backup(source, timestamp=stamp)

    assert first == backup_dir / f"playlist_{stamp}.json"
    assert second == backup_dir / f"playlist_{stamp}_001.json"
    assert first.read_text(encoding="utf-8") == '{"songs": ["first"]}'
    assert second.read_text(encoding="utf-8") == '{"songs": ["second"]}'


def test_backup_store_uses_microsecond_precision_for_default_names(
    tmp_path,
    monkeypatch,
):
    from datetime import datetime

    class FrozenDateTime:
        @staticmethod
        def now():
            return datetime(2026, 12, 28, 15, 30, 0, 123456)

    import astrakeys_platform.backups as backups_module

    monkeypatch.setattr(backups_module, "datetime", FrozenDateTime)
    source = tmp_path / "playlist.json"
    source.write_text("[]", encoding="utf-8")
    result = PlaylistBackupStore(tmp_path / "backups").backup(source)

    assert result is not None
    assert result.name == "playlist_20261228_153000_123456.json"


def test_backup_store_cleans_temporary_file_when_copy_fails(tmp_path, monkeypatch):
    import astrakeys_platform.backups as backups_module

    source = tmp_path / "playlist.json"
    source.write_text("[]", encoding="utf-8")
    backup_dir = tmp_path / "backups"
    store = PlaylistBackupStore(backup_dir)

    def fail_copy(*_args, **_kwargs):
        raise OSError("simulated disk error")

    monkeypatch.setattr(backups_module.shutil, "copy2", fail_copy)

    assert store.backup(source, timestamp="20261228_153000") is None
    assert not list(backup_dir.glob("playlist_*.json"))
    assert not list(backup_dir.glob(".playlist-backup-*.tmp"))


def test_backup_store_keeps_previous_snapshot_when_atomic_publish_fails(
    tmp_path,
    monkeypatch,
):
    import astrakeys_platform.backups as backups_module

    source = tmp_path / "playlist.json"
    source.write_text('{"songs": ["new"]}', encoding="utf-8")
    backup_dir = tmp_path / "backups"
    store = PlaylistBackupStore(backup_dir)
    existing = store.backup(source, timestamp="20261228_153000")
    assert existing is not None
    existing.write_text('{"songs": ["previous"]}', encoding="utf-8")
    source.write_text('{"songs": ["replacement"]}', encoding="utf-8")

    def fail_link(*_args, **_kwargs):
        raise OSError("simulated target lock")

    monkeypatch.setattr(backups_module.os, "link", fail_link)

    assert store.backup(source, timestamp="20261228_153000") is None
    assert existing.read_text(encoding="utf-8") == '{"songs": ["previous"]}'
    assert not list(backup_dir.glob("playlist_20261228_153000_*.json"))
    assert not list(backup_dir.glob(".playlist-backup-*.tmp"))



def test_backup_store_publishes_unique_names_for_concurrent_same_timestamp_calls(
    tmp_path,
    monkeypatch,
):
    import astrakeys_platform.backups as backups_module

    backup_dir = tmp_path / "backups"
    store = PlaylistBackupStore(backup_dir)
    first_source = tmp_path / "first.json"
    second_source = tmp_path / "second.json"
    first_source.write_text('{"songs": ["first"]}', encoding="utf-8")
    second_source.write_text('{"songs": ["second"]}', encoding="utf-8")

    original_copy = backups_module.shutil.copy2
    both_staged = Barrier(2)

    def synchronized_copy(source, destination):
        result = original_copy(source, destination)
        both_staged.wait(timeout=5)
        return result

    monkeypatch.setattr(backups_module.shutil, "copy2", synchronized_copy)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(
            store.backup, first_source, timestamp="20270102_120000"
        )
        second_future = executor.submit(
            store.backup, second_source, timestamp="20270102_120000"
        )
        first = first_future.result(timeout=10)
        second = second_future.result(timeout=10)

    assert first is not None
    assert second is not None
    assert first != second
    assert {
        first.read_text(encoding="utf-8"),
        second.read_text(encoding="utf-8"),
    } == {
        '{"songs": ["first"]}',
        '{"songs": ["second"]}',
    }
