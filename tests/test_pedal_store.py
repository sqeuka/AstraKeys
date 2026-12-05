from __future__ import annotations

import json

import pytest

from astrakeys_platform.pedal import PedalStore


DEFAULTS = {"-", "=", "[", "]"}


def test_pedal_store_uses_defaults_when_file_is_missing_or_empty(tmp_path):
    path = tmp_path / "pedal.json"
    store = PedalStore(path, DEFAULTS)

    assert store.load() == DEFAULTS
    path.write_text("[]", encoding="utf-8")
    assert store.load() == DEFAULTS


def test_pedal_store_loads_only_single_character_string_keys(tmp_path):
    path = tmp_path / "pedal.json"
    path.write_text(json.dumps(["-", "x", "bad", 10, None, "x"]), encoding="utf-8")
    store = PedalStore(path, DEFAULTS)

    assert store.load() == {"-", "x"}


def test_pedal_store_ignores_invalid_json_roots(tmp_path):
    path = tmp_path / "pedal.json"
    path.write_text('{"wrong": "shape"}', encoding="utf-8")
    store = PedalStore(path, DEFAULTS)

    assert store.load() == DEFAULTS


def test_pedal_store_saves_sorted_unique_keys_using_existing_json_schema(tmp_path):
    path = tmp_path / "pedal.json"
    store = PedalStore(path, DEFAULTS)

    assert store.save({"z", "a", "m"})
    assert json.loads(path.read_text(encoding="utf-8")) == ["a", "m", "z"]
    assert not list(tmp_path.glob("*.tmp"))


def test_pedal_store_rejects_malformed_keys(tmp_path):
    store = PedalStore(tmp_path / "pedal.json", DEFAULTS)

    with pytest.raises(ValueError):
        store.save({"too-long"})
