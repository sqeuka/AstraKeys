from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import astrakeys_platform.settings as settings_module
from astrakeys_platform.settings import SettingsStore, get_settings_store


def test_store_loads_missing_file_as_empty_without_creating_it(tmp_path):
    settings_file = tmp_path / "settings.json"
    store = SettingsStore(settings_file)

    assert store.load() == {}
    assert not settings_file.exists()


def test_store_update_preserves_unknown_fields_and_removes_legacy_keys(tmp_path):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "lang": "ru",
                "theme": "gold",
                "plugin_option": {"enabled": True},
                "initial_transpose": 3,
            }
        ),
        encoding="utf-8",
    )
    store = SettingsStore(settings_file)

    updated = store.update(
        {"lang": "en", "bpm": 120},
        remove=("initial_transpose", "auto_hold_ms"),
    )

    assert updated == {
        "lang": "en",
        "theme": "gold",
        "plugin_option": {"enabled": True},
        "bpm": 120,
    }
    assert json.loads(settings_file.read_text(encoding="utf-8")) == updated


def test_store_rejects_non_object_json_and_recovers_on_next_update(tmp_path):
    settings_file = tmp_path / "settings.json"
    original = '["not", "an", "object"]'
    settings_file.write_text(original, encoding="utf-8")
    store = SettingsStore(settings_file)

    assert store.load() == {}
    backups = list(tmp_path.glob("settings.json.corrupt-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original

    assert store.update({"lang": "en"}) == {"lang": "en"}
    assert json.loads(settings_file.read_text(encoding="utf-8")) == {"lang": "en"}
    assert backups[0].read_text(encoding="utf-8") == original


def test_store_reports_corrupt_json_as_empty_settings(tmp_path):
    settings_file = tmp_path / "settings.json"
    original = "{ broken"
    settings_file.write_text(original, encoding="utf-8")
    store = SettingsStore(settings_file)

    assert store.load() == {}
    backups = list(tmp_path.glob("settings.json.corrupt-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original


def test_store_blocks_recovery_write_when_corrupt_backup_fails(tmp_path, monkeypatch):
    settings_file = tmp_path / "settings.json"
    original = "{ broken"
    settings_file.write_text(original, encoding="utf-8")
    store = SettingsStore(settings_file)

    def fail_backup(*_args, **_kwargs):
        raise OSError("simulated backup permission failure")

    monkeypatch.setattr(settings_module.shutil, "copy2", fail_backup)
    assert store.load() == {}

    with pytest.raises(RuntimeError, match="could not be backed up safely"):
        store.update({"lang": "en"})
    with pytest.raises(RuntimeError, match="could not be backed up safely"):
        store.save({"lang": "en"})

    assert settings_file.read_text(encoding="utf-8") == original


def test_store_direct_save_backs_up_corrupt_file_before_replacement(tmp_path):
    settings_file = tmp_path / "settings.json"
    original = "{ broken"
    settings_file.write_text(original, encoding="utf-8")
    store = SettingsStore(settings_file)

    assert store.save({"lang": "en"}) == {"lang": "en"}

    backups = list(tmp_path.glob("settings.json.corrupt-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original
    assert json.loads(settings_file.read_text(encoding="utf-8")) == {"lang": "en"}


def test_store_blocks_updates_when_existing_file_cannot_be_read(tmp_path, monkeypatch):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text('{"lang": "ru"}', encoding="utf-8")
    store = SettingsStore(settings_file)
    original_open = Path.open

    def fail_read(path_obj, *args, **kwargs):
        if path_obj == settings_file and args and args[0] == "r":
            raise PermissionError("simulated read denial")
        return original_open(path_obj, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_read)
    assert store.load() == {}
    with pytest.raises(RuntimeError, match="could not be backed up safely"):
        store.update({"lang": "en"})
    monkeypatch.undo()
    assert settings_file.read_text(encoding="utf-8") == '{"lang": "ru"}'


def test_cached_store_reuses_instances_for_the_same_normalized_path(tmp_path):
    path = tmp_path / "settings.json"

    assert get_settings_store(path) is get_settings_store(path.resolve())


def test_concurrent_updates_do_not_lose_independent_settings(tmp_path):
    store = get_settings_store(tmp_path / "settings.json")
    updates = range(32)

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(
            executor.map(
                lambda value: store.update({f"option_{value}": value}),
                updates,
            )
        )

    saved = store.load()
    assert len(saved) == 32
    assert all(saved[f"option_{value}"] == value for value in updates)


def test_update_requires_mapping_values(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")

    with pytest.raises(TypeError):
        store.update([("lang", "en")])
