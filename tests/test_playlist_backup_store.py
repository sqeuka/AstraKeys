from __future__ import annotations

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
