from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6 import QtCore, QtWidgets

from astrakeys_ui import recordings_manager
from astrakeys_ui.recordings_manager import RecordingsManagerDialog


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _tr(message, **values):
    suffix = " ".join(f"{key}={value}" for key, value in values.items())
    return f"{message} {suffix}".strip()


class FakeBot:
    def __init__(self, recordings_index=None, *, save_result=True):
        self.recordings_index = list(recordings_index or [])
        self.is_playback = False
        self.save_result = save_result
        self.calls = []

    def load_recording(self, path):
        self.calls.append(("load", Path(path)))
        return True

    def start_playback(self):
        self.calls.append(("start",))

    def stop_playback(self):
        self.calls.append(("stop",))
        self.is_playback = False

    def preview_recording(self, path, *, seconds):
        self.calls.append(("preview", Path(path), seconds))
        return True

    def save_recordings_index(self):
        self.calls.append(("save",))
        return self.save_result


def _dialog(tmp_path, bot):
    _app()
    recordings_dir = tmp_path / "recordings"
    recordings_dir.mkdir(parents=True, exist_ok=True)
    return RecordingsManagerDialog(
        bot,
        translate=_tr,
        recordings_dir=recordings_dir,
        recordings_index_path=tmp_path / "recordings_index.json",
        editor_dialog_factory=lambda *_args, **_kwargs: SimpleNamespace(exec=lambda: 0),
        button_factory=lambda label: QtWidgets.QPushButton(label),
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, 0.0),
        ("bad", 0.0),
        (float("inf"), 0.0),
        (float("nan"), 0.0),
        (-1, 0.0),
        ("2.5", 2.5),
        (0, 0.0),
    ],
)
def test_safe_duration_rejects_invalid_values(value, expected):
    assert RecordingsManagerDialog._safe_duration(value) == expected


def test_refresh_list_filters_sorts_and_restores_selection(tmp_path):
    bot = FakeBot([
        {"name": "Beta", "json_file": "beta.json", "date": "2025-02-01", "duration": 8, "favorite": False},
        {"name": "Alpha", "json_file": "alpha.json", "date": "2025-01-01", "duration": 12, "favorite": True},
        "invalid entry",
    ])
    dialog = _dialog(tmp_path, bot)

    assert dialog.list_widget.count() == 2
    assert "Beta" in dialog.list_widget.item(0).text()

    dialog.list_widget.setCurrentRow(0)
    dialog.sort_combo.setCurrentIndex(2)

    assert dialog.list_widget.item(0).text().find("Alpha") >= 0
    assert dialog.list_widget.item(1).text().find("Beta") >= 0
    assert dialog.get_selected_index() == 0
    assert dialog.list_widget.currentItem().data(QtCore.Qt.ItemDataRole.UserRole) == "beta.json"

    dialog.search_input.setText("alpha")
    dialog.refresh_list()
    assert dialog.list_widget.count() == 1
    assert "Alpha" in dialog.list_widget.item(0).text()
    assert "shown=1" in dialog.count_label.text()

    dialog.close()


def test_rename_avoids_duplicate_names_and_favorite_toggle_persists(tmp_path, monkeypatch):
    bot = FakeBot([
        {"name": "Existing", "json_file": "one.json", "date": "2025-01-02", "duration": 1},
        {"name": "Other", "json_file": "two.json", "date": "2025-01-01", "duration": 2},
    ])
    dialog = _dialog(tmp_path, bot)
    dialog.list_widget.setCurrentRow(1)
    monkeypatch.setattr(
        QtWidgets.QInputDialog,
        "getText",
        lambda *args, **kwargs: ("Existing", True),
    )

    dialog.rename_selected()

    assert bot.recordings_index[1]["name"] == "Existing (2)"
    assert ("save",) in bot.calls

    dialog.list_widget.setCurrentRow(1)
    dialog.toggle_favorite()

    assert bot.recordings_index[1]["favorite"] is True
    assert bot.calls.count(("save",)) == 2
    dialog.close()


def test_failed_index_save_rolls_back_favorite_and_rename(tmp_path, monkeypatch):
    bot = FakeBot([
        {"name": "Original", "json_file": "one.json", "date": "2025-01-02", "duration": 1},
    ], save_result=False)
    dialog = _dialog(tmp_path, bot)
    dialog.list_widget.setCurrentRow(0)
    warnings = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *args: warnings.append(args))
    monkeypatch.setattr(
        QtWidgets.QInputDialog,
        "getText",
        lambda *args, **kwargs: ("Changed", True),
    )

    dialog.toggle_favorite()
    assert bot.recordings_index[0].get("favorite", False) is False

    dialog.rename_selected()
    assert bot.recordings_index[0]["name"] == "Original"
    assert len(warnings) == 2
    dialog.close()


def test_delete_selected_removes_index_entry_and_only_its_recording_files(tmp_path, monkeypatch):
    bot = FakeBot([
        {"name": "Remove me", "json_file": "remove.json", "midi_file": "remove.mid"},
        {"name": "Keep me", "json_file": "keep.json"},
    ])
    dialog = _dialog(tmp_path, bot)
    (dialog.recordings_dir / "remove.json").write_text("{}", encoding="utf-8")
    (dialog.recordings_dir / "remove.mid").write_bytes(b"MThd")
    (dialog.recordings_dir / "keep.json").write_text("{}", encoding="utf-8")
    dialog.list_widget.setCurrentRow(0)
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *args, **kwargs: QtWidgets.QMessageBox.StandardButton.Yes,
    )

    dialog.delete_selected()

    assert [entry["name"] for entry in bot.recordings_index] == ["Keep me"]
    assert not (dialog.recordings_dir / "remove.json").exists()
    assert not (dialog.recordings_dir / "remove.mid").exists()
    assert (dialog.recordings_dir / "keep.json").exists()
    dialog.close()


def test_preview_stops_existing_playback_and_schedules_retry(tmp_path, monkeypatch):
    bot = FakeBot([
        {"name": "Preview", "json_file": "preview.json"},
    ])
    dialog = _dialog(tmp_path, bot)
    recording_file = dialog.recordings_dir / "preview.json"
    recording_file.write_text("{}", encoding="utf-8")
    dialog.list_widget.setCurrentRow(0)
    bot.is_playback = True
    scheduled = []
    monkeypatch.setattr(
        QtCore.QTimer,
        "singleShot",
        lambda delay, callback: scheduled.append((delay, callback)),
    )

    dialog.preview_selected()

    assert ("stop",) in bot.calls
    assert scheduled == [(150, dialog.preview_selected)]
    assert not any(call[0] == "preview" for call in bot.calls)
    dialog.close()


def test_import_archive_allocates_unique_names_and_rolls_back_on_save_failure(
    tmp_path, monkeypatch
):
    bot = FakeBot([
        {"name": "Clip", "json_file": "old.json"},
    ])
    dialog = _dialog(tmp_path, bot)
    imported = [{
        "name": "Clip",
        "json_original": "clip.json",
        "json_bytes": b'{"events":[]}',
        "midi_original": "clip.mid",
        "midi_bytes": b"MThd\x00",
        "date": "2026-01-01",
        "favorite": True,
        "duration": 3.5,
    }]
    monkeypatch.setattr(recordings_manager, "_read_recordings_archive", lambda _path: imported)
    monkeypatch.setattr(
        QtWidgets.QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: ("import.zip", "zip"),
    )
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *args: None)

    dialog.import_recordings_zip()

    assert bot.recordings_index[-1]["name"] == "Clip (2)"
    assert (dialog.recordings_dir / "clip.json").read_bytes() == b'{"events":[]}'
    assert (dialog.recordings_dir / "clip.mid").read_bytes() == b"MThd\x00"
    dialog.close()

    failing_bot = FakeBot([], save_result=False)
    failing_dialog = _dialog(tmp_path / "failure", failing_bot)
    errors = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical", lambda *args: errors.append(args))
    failing_dialog.import_recordings_zip()

    assert failing_bot.recordings_index == []
    assert list(failing_dialog.recordings_dir.iterdir()) == []
    assert errors
    failing_dialog.close()
