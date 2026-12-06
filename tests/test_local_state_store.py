from __future__ import annotations

import json

from astrakeys_platform.local_state import (
    DraftStore,
    PlaybackHistoryStore,
    SongProfileStore,
)


def test_draft_store_loads_missing_file_and_saves_text_atomically(tmp_path):
    path = tmp_path / "draft.txt"
    store = DraftStore(path)

    assert store.load() == ""
    assert store.save("unfinished notes")
    assert store.load() == "unfinished notes"
    assert not list(tmp_path.glob("*.tmp"))


def test_draft_store_removes_file_for_empty_or_whitespace_content(tmp_path):
    path = tmp_path / "draft.txt"
    path.write_text("old draft", encoding="utf-8")
    store = DraftStore(path)

    assert store.save("  \n\t")
    assert store.load() == ""
    assert not path.exists()


def test_history_store_handles_missing_and_invalid_files(tmp_path):
    path = tmp_path / "history.json"
    store = PlaybackHistoryStore(path)

    assert store.load() == []
    path.write_text("{ broken", encoding="utf-8")
    assert store.load() == []
    path.write_text('{"not": "a list"}', encoding="utf-8")
    assert store.load() == []


def test_history_store_keeps_only_the_most_recent_500_entries(tmp_path):
    path = tmp_path / "history.json"
    store = PlaybackHistoryStore(path)
    entries = [{"index": index} for index in range(520)]

    assert store.save(entries)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == entries[-500:]
    assert store.load() == entries[-500:]


def test_song_profile_store_migrates_removed_transpose_fields(tmp_path):
    path = tmp_path / "profiles.json"
    original = {
        "Song A": {"speed": 1.2, "transpose": 2},
        "Song B": {"favorite": True},
        "metadata": "legacy-compatible",
    }
    path.write_text(json.dumps(original), encoding="utf-8")
    store = SongProfileStore(path)

    profiles = store.load()

    assert profiles == {
        "Song A": {"speed": 1.2},
        "Song B": {"favorite": True},
        "metadata": "legacy-compatible",
    }
    assert json.loads(path.read_text(encoding="utf-8")) == profiles


def test_song_profile_store_rejects_non_object_roots(tmp_path):
    path = tmp_path / "profiles.json"
    path.write_text('["not", "an", "object"]', encoding="utf-8")
    store = SongProfileStore(path)

    assert store.load() == {}
