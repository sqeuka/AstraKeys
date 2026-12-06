from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PyQt6 import QtWidgets

from astrakeys_core import recording_editor as _recording_editor_ops
from astrakeys_core.recordings import _safe_archive_filename
from astrakeys_ui.recording_editor import RecordingEditorDialog

_APP = None


def _get_application():
    global _APP
    application = QtWidgets.QApplication.instance()
    if application is None:
        _APP = QtWidgets.QApplication([])
        application = _APP
    return application


def _translate(message_key: str, **_kwargs) -> str:
    return message_key


class FakeBot:
    def __init__(self):
        self.recordings_index = [
            {
                "name": "Practice",
                "json_file": "practice.json",
                "date": "2026-12-06T10:00:00",
                "duration": 0.7,
                "favorite": False,
                "midi_file": None,
            }
        ]
        self.is_playback = False
        self.playback_events = []
        self._preview_active = False
        self.updated_recording = None
        self.saved_recordings = []
        self.started_playback_limits = []
        self.stop_calls = 0

    def stop_playback(self):
        self.stop_calls += 1
        self.is_playback = False

    def start_playback(self, limit_seconds=0):
        self.started_playback_limits.append(limit_seconds)
        self.is_playback = True

    def update_recording_events(self, json_filename, events):
        self.updated_recording = (json_filename, [dict(event) for event in events])
        self.recordings_index[0]["duration"] = max(event["time"] for event in events)
        return True

    def save_recording_events(self, name, events):
        self.saved_recordings.append((name, [dict(event) for event in events]))
        return name


def _create_dialog(tmp_path):
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir()
    events = [
        {"time": 0.1, "key": "q", "action": "press"},
        {"time": 0.4, "key": "q", "action": "release"},
        {"time": 0.5, "key": "w", "action": "press"},
        {"time": 0.8, "key": "w", "action": "release"},
    ]
    (recordings_dir / "practice.json").write_text(
        json.dumps({"song_name": "Practice", "events": events}),
        encoding="utf-8",
    )
    bot = FakeBot()
    dialog = RecordingEditorDialog(
        bot,
        translate=_translate,
        recordings_dir=recordings_dir,
        button_factory=QtWidgets.QPushButton,
        safe_filename=_safe_archive_filename,
        operations=_recording_editor_ops,
    )
    return dialog, bot


def test_recording_editor_loads_events_from_injected_directory(tmp_path):
    app = _get_application()
    dialog, _bot = _create_dialog(tmp_path)

    assert dialog.edit_combo.currentData() == "practice.json"
    assert len(dialog._working_events) == 4
    assert dialog.notes_list.count() == 2
    assert dialog._working_events[0]["key"] == "q"

    dialog.close()
    app.processEvents()


def test_recording_editor_edit_undo_redo_and_save_use_bot_contract(tmp_path):
    app = _get_application()
    dialog, bot = _create_dialog(tmp_path)

    dialog.notes_list.setCurrentRow(0)
    assert dialog.key_edit.text() == "q"
    assert dialog.start_spin.value() == 0.1

    dialog.key_edit.setText("e")
    dialog.start_spin.setValue(0.2)
    dialog._apply_note_edit()

    assert dialog._working_events[:2] == [
        {"time": 0.2, "key": "e", "action": "press"},
        {"time": 0.5, "key": "e", "action": "release"},
    ]
    assert dialog._dirty is True

    dialog._undo()
    assert dialog._working_events[0]["key"] == "q"
    dialog._redo()
    assert dialog._working_events[0]["key"] == "e"

    assert dialog._save_changes() is True
    assert bot.updated_recording[0] == "practice.json"
    assert bot.updated_recording[1][0]["key"] == "e"
    assert dialog._dirty is False

    dialog.close()
    app.processEvents()


def test_recording_editor_preview_uses_injected_bot(tmp_path):
    app = _get_application()
    dialog, bot = _create_dialog(tmp_path)

    dialog._preview_working()

    assert bot.playback_events
    assert bot._preview_active is True
    assert bot.started_playback_limits == [10.0]

    dialog.close()
    app.processEvents()


def test_recording_editor_rejects_unsafe_recording_paths(tmp_path):
    app = _get_application()
    dialog, _bot = _create_dialog(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text(
        json.dumps({"events": [{"time": 0.1, "key": "q", "action": "press"}]}),
        encoding="utf-8",
    )

    assert dialog._load_events("../outside.json") is None
    assert dialog._load_events("missing.json") is None

    dialog.close()
    app.processEvents()


def test_recording_editor_ui_import_does_not_load_application_entry_point():
    repository_root = Path(__file__).resolve().parents[1]
    command = (
        "import sys; "
        "import astrakeys_ui.recording_editor; "
        "assert 'AstraKeys' not in sys.modules"
    )

    subprocess.run(
        [sys.executable, "-c", command],
        check=True,
        cwd=repository_root,
        capture_output=True,
        text=True,
    )
