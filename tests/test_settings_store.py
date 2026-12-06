from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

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
    settings_file.write_text('["not", "an", "object"]', encoding="utf-8")
    store = SettingsStore(settings_file)

    assert store.load() == {}
    assert store.update({"lang": "en"}) == {"lang": "en"}


def test_store_reports_corrupt_json_as_empty_settings(tmp_path):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text("{ broken", encoding="utf-8")
    store = SettingsStore(settings_file)

    assert store.load() == {}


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
