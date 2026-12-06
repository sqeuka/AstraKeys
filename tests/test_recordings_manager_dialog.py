from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PyQt6 import QtCore, QtWidgets

from astrakeys_ui.recordings_manager import RecordingsManagerDialog

_APP = None


def _get_application():
    global _APP
    application = QtWidgets.QApplication.instance()
    if application is None:
        _APP = QtWidgets.QApplication([])
        application = _APP
    return application


def _translate(key: str, **_kwargs) -> str:
    return key


class FakeBot:
    def __init__(self, *, save_success: bool = True):
        self.recordings_index = [
            {
                "name": "Beta",
                "json_file": "beta.json",
                "date": "2026-12-02T10:00:00",
                "duration": 3.5,
                "favorite": False,
                "midi_file": None,
            },
            {
                "name": "Alpha",
                "json_file": "alpha.json",
                "date": "2026-12-01T10:00:00",
                "duration": 5.0,
                "favorite": True,
                "midi_file": "alpha.mid",
            },
        ]
        self.is_playback = False
        self.save_success = save_success

    def save_recordings_index(self) -> bool:
        return self.save_success

    def load_recording(self, _path) -> bool:
        return True

    def start_playback(self) -> None:
        pass

    def stop_playback(self) -> None:
        pass

    def preview_recording(self, _path, *, seconds: float) -> bool:
        return True


def _create_dialog(tmp_path, bot):
    return RecordingsManagerDialog(
        bot,
        translate=_translate,
        recordings_dir=tmp_path / "recordings",
        recordings_index_path=tmp_path / "recordings_index.json",
        editor_dialog_factory=lambda *_args, **_kwargs: QtWidgets.QDialog(),
        button_factory=QtWidgets.QPushButton,
    )


def test_recordings_dialog_filters_entries_by_title(tmp_path):
    app = _get_application()
    dialog = _create_dialog(tmp_path, FakeBot())

    dialog.search_input.setText("alpha")
    dialog.refresh_list()

    assert dialog.list_widget.count() == 1
    assert "Alpha" in dialog.list_widget.item(0).text()
    assert dialog.list_widget.item(0).data(QtCore.Qt.ItemDataRole.UserRole) == "alpha.json"

    dialog.close()
    app.processEvents()


def test_recordings_dialog_preserves_selected_file_when_sorting(tmp_path):
    app = _get_application()
    dialog = _create_dialog(tmp_path, FakeBot())

    dialog.list_widget.setCurrentRow(0)
    assert dialog.list_widget.currentItem().data(QtCore.Qt.ItemDataRole.UserRole) == "beta.json"

    dialog.sort_combo.setCurrentIndex(2)

    assert dialog.list_widget.currentItem().data(QtCore.Qt.ItemDataRole.UserRole) == "beta.json"
    assert dialog.list_widget.currentRow() == 1

    dialog.close()
    app.processEvents()


def test_recordings_dialog_rolls_back_rename_when_index_save_fails(
    tmp_path, monkeypatch
):
    app = _get_application()
    bot = FakeBot(save_success=False)
    dialog = _create_dialog(tmp_path, bot)
    dialog.list_widget.setCurrentRow(0)

    monkeypatch.setattr(
        QtWidgets.QInputDialog,
        "getText",
        lambda *_args, **_kwargs: ("Renamed", True),
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *_args, **_kwargs: QtWidgets.QMessageBox.StandardButton.Ok,
    )

    dialog.rename_selected()

    assert bot.recordings_index[0]["name"] == "Beta"
    assert "Beta" in dialog.list_widget.item(0).text()

    dialog.close()
    app.processEvents()


def test_recordings_ui_module_import_does_not_load_application_entry_point():
    repository_root = Path(__file__).resolve().parents[1]
    command = (
        "import sys; "
        "import astrakeys_ui.recordings_manager; "
        "assert 'AstraKeys' not in sys.modules"
    )

    subprocess.run(
        [sys.executable, "-c", command],
        check=True,
        cwd=repository_root,
        capture_output=True,
        text=True,
    )
