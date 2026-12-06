from __future__ import annotations

import json

from astrakeys_platform.playlist_store import PlaylistStore


def test_missing_playlist_is_distinct_from_an_empty_playlist(tmp_path):
    store = PlaylistStore(tmp_path / "playlist.json")

    assert store.load() is None
    assert not store.path.exists()


def test_loads_legacy_entries_and_skips_non_object_items(tmp_path):
    path = tmp_path / "playlist.json"
    original = [
        {"name": "First", "content": "qwe"},
        "legacy-invalid-item",
        {"name": "Second", "song": "rty"},
    ]
    path.write_text(json.dumps(original), encoding="utf-8")
    store = PlaylistStore(path)

    assert store.load() == [original[0], original[2]]


def test_empty_list_is_a_valid_saved_playlist(tmp_path):
    path = tmp_path / "playlist.json"
    path.write_text("[]", encoding="utf-8")
    store = PlaylistStore(path)

    assert store.load() == []


def test_non_list_and_corrupt_json_do_not_raise(tmp_path):
    path = tmp_path / "playlist.json"
    store = PlaylistStore(path)

    path.write_text('{"name": "not a playlist"}', encoding="utf-8")
    assert store.load() is None

    path.write_text("{ broken", encoding="utf-8")
    assert store.load() is None


def test_save_preserves_the_existing_playlist_schema_and_is_atomic(tmp_path):
    path = tmp_path / "playlist.json"
    store = PlaylistStore(path)
    songs = [("First", "qwe"), ("Second", "[rty]")]

    assert store.save(songs)
    assert json.loads(path.read_text(encoding="utf-8")) == [
        {"name": "First", "content": "qwe"},
        {"name": "Second", "content": "[rty]"},
    ]
    assert not list(tmp_path.glob("*.tmp"))
