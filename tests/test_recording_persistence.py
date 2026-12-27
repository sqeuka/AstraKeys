from __future__ import annotations

import json

import AstraKeys
from astrakeys_platform.recording_files import RecordingFileStore
from astrakeys_platform.recordings import RecordingIndexStore


def _recording_bot(tmp_path, monkeypatch):
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    index_path = tmp_path / "recordings_index.json"
    monkeypatch.setattr(AstraKeys, "RECORDINGS_DIR", str(recordings_dir))
    monkeypatch.setattr(AstraKeys, "RECORDINGS_INDEX", str(index_path))
    monkeypatch.setattr(AstraKeys, "HAS_MIDI", False)

    # QObject must be initialized even when the test intentionally skips the
    # bot's hardware, listener threads, settings and GUI bootstrap.
    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.recording_index_store = RecordingIndexStore(index_path)
    bot.recording_file_store = RecordingFileStore(
        recordings_dir, bot.recording_index_store
    )
    bot.recordings_index = [
        {
            "name": "Original",
            "json_file": "recording.json",
            "midi_file": None,
            "date": "2026-12-03T00:00:00",
            "favorite": False,
            "duration": 0.3,
        }
    ]
    data = {
        "song_name": "Original",
        "events": [
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.3, "key": "q", "action": "release"},
        ],
    }
    (recordings_dir / "recording.json").write_text(
        json.dumps(data), encoding="utf-8"
    )
    index_path.write_text(json.dumps(bot.recordings_index), encoding="utf-8")
    return bot, recordings_dir, index_path, data


def test_editing_a_recording_updates_the_original_file_without_adding_a_duplicate(
    tmp_path, monkeypatch
):
    bot, recordings_dir, index_path, old_data = _recording_bot(tmp_path, monkeypatch)
    updated_events = [
        {"time": 0.2, "key": "w", "action": "press"},
        {"time": 0.7, "key": "w", "action": "release"},
    ]

    assert bot.update_recording_events("recording.json", updated_events) is True
    saved = json.loads((recordings_dir / "recording.json").read_text(encoding="utf-8"))
    index = json.loads(index_path.read_text(encoding="utf-8"))
    assert saved["events"] == updated_events
    assert len(index) == 1
    assert index[0]["json_file"] == "recording.json"
    assert index[0]["duration"] == 0.7
    assert saved["song_name"] == old_data["song_name"]


def test_failed_index_write_rolls_back_recording_file_and_index(
    tmp_path, monkeypatch
):
    bot, recordings_dir, index_path, old_data = _recording_bot(tmp_path, monkeypatch)
    original_entry = dict(bot.recordings_index[0])
    bot.recording_index_store.save = lambda: False
    changed = [
        {"time": 0.4, "key": "e", "action": "press"},
        {"time": 0.9, "key": "e", "action": "release"},
    ]

    assert bot.update_recording_events("recording.json", changed) is False
    saved = json.loads((recordings_dir / "recording.json").read_text(encoding="utf-8"))
    assert saved["events"] == old_data["events"]
    assert bot.recordings_index[0] == original_entry
    assert json.loads(index_path.read_text(encoding="utf-8"))[0] == original_entry


def test_corrupt_recording_index_is_backed_up_before_reset(tmp_path, monkeypatch):
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    index_path = tmp_path / "recordings_index.json"
    index_path.write_text("{ broken json", encoding="utf-8")
    monkeypatch.setattr(AstraKeys, "RECORDINGS_DIR", str(recordings_dir))
    monkeypatch.setattr(AstraKeys, "RECORDINGS_INDEX", str(index_path))

    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.recording_index_store = RecordingIndexStore(index_path)
    bot.recording_file_store = RecordingFileStore(
        recordings_dir, bot.recording_index_store
    )
    bot.recordings_index = []
    bot.load_recordings_index()

    backups = list(tmp_path.glob("recordings_index.json.corrupt-*.bak"))
    assert bot.recordings_index == []
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{ broken json"


def test_editing_without_midi_support_detaches_and_removes_stale_sidecar(
    tmp_path, monkeypatch
):
    bot, recordings_dir, index_path, _old_data = _recording_bot(tmp_path, monkeypatch)
    stale_midi = recordings_dir / "recording.mid"
    stale_midi.write_bytes(b"old MIDI data")
    bot.recordings_index[0]["midi_file"] = stale_midi.name
    index_path.write_text(json.dumps(bot.recordings_index), encoding="utf-8")

    changed = [
        {"time": 0.2, "key": "w", "action": "press"},
        {"time": 0.7, "key": "w", "action": "release"},
    ]

    assert bot.update_recording_events("recording.json", changed) is True

    saved_index = json.loads(index_path.read_text(encoding="utf-8"))
    saved_recording = json.loads(
        (recordings_dir / "recording.json").read_text(encoding="utf-8")
    )
    assert saved_index[0]["midi_file"] is None
    assert saved_recording["events"] == changed
    assert not stale_midi.exists()


def test_failed_edit_keeps_existing_midi_sidecar_when_index_commit_fails(
    tmp_path, monkeypatch
):
    bot, recordings_dir, index_path, old_data = _recording_bot(tmp_path, monkeypatch)
    stale_midi = recordings_dir / "recording.mid"
    original_midi = b"original MIDI data"
    stale_midi.write_bytes(original_midi)
    bot.recordings_index[0]["midi_file"] = stale_midi.name
    index_path.write_text(json.dumps(bot.recordings_index), encoding="utf-8")
    original_entry = dict(bot.recordings_index[0])
    bot.recording_index_store.save = lambda: False

    changed = [
        {"time": 0.4, "key": "e", "action": "press"},
        {"time": 0.9, "key": "e", "action": "release"},
    ]

    assert bot.update_recording_events("recording.json", changed) is False

    saved_recording = json.loads(
        (recordings_dir / "recording.json").read_text(encoding="utf-8")
    )
    assert saved_recording["events"] == old_data["events"]
    assert bot.recordings_index[0] == original_entry
    assert stale_midi.read_bytes() == original_midi


def test_failed_recording_save_is_retained_and_can_be_retried(tmp_path, monkeypatch):
    from astrakeys_core.recording_session import RecordingSession

    bot, _recordings_dir, _index_path, _data = _recording_bot(tmp_path, monkeypatch)
    now = [1.0]
    bot.recording_session = RecordingSession(clock=lambda: now[0])
    bot.song_name = "Song"
    bot._gui_update = lambda: None
    attempts = []

    def fail_then_succeed(name, events):
        attempts.append((name, events))
        return None if len(attempts) == 1 else name

    bot._save_recording = fail_then_succeed
    assert bot.recording_session.start("Song") is True
    bot.recording_session.append("q", "press")
    now[0] = 1.2
    bot.recording_session.append("q", "release")

    assert bot.stop_recording() is False
    assert bot._pending_recording_save is not None
    assert bot.recording_session.is_recording is False
    assert bot.start_recording() is False

    assert bot.stop_recording() is True
    assert bot._pending_recording_save is None
    assert len(attempts) == 2
    assert attempts[0] == attempts[1]


def test_start_recording_cannot_overwrite_a_pending_unsaved_capture(
    tmp_path, monkeypatch
):
    from astrakeys_core.recording_session import RecordingSession

    bot, _recordings_dir, _index_path, _data = _recording_bot(tmp_path, monkeypatch)
    now = [1.0]
    bot.recording_session = RecordingSession(clock=lambda: now[0])
    bot.song_name = "Song"
    bot._gui_update = lambda: None
    bot._save_recording = lambda _name, _events: None
    assert bot.recording_session.start("Song") is True
    bot.recording_session.append("q", "press")
    now[0] = 1.2
    bot.recording_session.append("q", "release")

    assert bot.stop_recording() is False
    assert bot.start_recording() is False
    assert bot._pending_recording_save is not None
    assert bot.recording_session.is_recording is False


def test_successful_recording_save_does_not_leave_a_pending_capture(tmp_path, monkeypatch):
    from astrakeys_core.recording_session import RecordingSession

    bot, _recordings_dir, _index_path, _data = _recording_bot(tmp_path, monkeypatch)
    now = [2.0]
    bot.recording_session = RecordingSession(clock=lambda: now[0])
    bot.song_name = "Song"
    bot._gui_update = lambda: None
    bot._save_recording = lambda name, events: name
    assert bot.recording_session.start("Song") is True
    bot.recording_session.append("q", "press")
    now[0] = 2.2
    bot.recording_session.append("q", "release")

    assert bot.stop_recording() is True
    assert bot._pending_recording_save is None


def test_corrupt_recording_index_is_not_overwritten_when_backup_fails(
    tmp_path, monkeypatch
):
    import astrakeys_platform.recordings as recordings_module

    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    index_path = tmp_path / "recordings_index.json"
    original = "{ broken recording index"
    index_path.write_text(original, encoding="utf-8")
    store = RecordingIndexStore(index_path)

    def fail_backup(*_args, **_kwargs):
        raise OSError("simulated backup permission failure")

    monkeypatch.setattr(recordings_module.shutil, "copy2", fail_backup)
    assert store.load() == []
    assert store.save() is False
    assert index_path.read_text(encoding="utf-8") == original


def test_recording_index_can_recover_after_corrupt_file_backup_succeeds(
    tmp_path,
):
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    index_path = tmp_path / "recordings_index.json"
    original = "{ broken recording index"
    index_path.write_text(original, encoding="utf-8")
    store = RecordingIndexStore(index_path)

    assert store.load() == []
    backups = list(tmp_path.glob("recordings_index.json.corrupt-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original

    store.entries = [{"name": "Recovered", "json_file": "recovered.json"}]
    assert store.save() is True
    assert json.loads(index_path.read_text(encoding="utf-8")) == store.entries
    assert backups[0].read_text(encoding="utf-8") == original


def test_midi_exporter_exception_keeps_json_recording_and_removes_partial_sidecar(
    tmp_path,
):
    recordings_dir = tmp_path / "recordings"
    index_path = tmp_path / "recordings_index.json"
    index_store = RecordingIndexStore(index_path)
    file_store = RecordingFileStore(recordings_dir, index_store)

    def fail_after_partial_write(_events, temporary_path):
        with open(temporary_path, "wb") as target:
            target.write(b"partial MIDI")
        raise RuntimeError("simulated MIDI exporter failure")

    name = file_store.save(
        "Keyboard take",
        [
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.3, "key": "q", "action": "release"},
        ],
        midi_exporter=fail_after_partial_write,
    )

    assert name == "Keyboard take"
    assert len(index_store.entries) == 1
    entry = index_store.entries[0]
    assert entry["midi_file"] is None
    recording = json.loads(
        (recordings_dir / entry["json_file"]).read_text(encoding="utf-8")
    )
    assert [(event["action"], event["key"]) for event in recording["events"]] == [
        ("press", "q"),
        ("release", "q"),
    ]
    assert not list(recordings_dir.glob("*.mid"))
    assert not list(recordings_dir.glob("*.mid.tmp"))

