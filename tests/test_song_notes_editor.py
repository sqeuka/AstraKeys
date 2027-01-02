from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

import AstraKeys
from astrakeys_ui.song_notes_editor import SongNotesEditorDialog


def test_song_notes_editor_emits_updated_text_and_start_offset():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = SongNotesEditorDialog("q w e", translate=AstraKeys.tr)

    emitted = []
    dialog.song_saved.connect(
        lambda content, offset: emitted.append((content, offset))
    )
    dialog.editor.setPlainText("q w e r")
    dialog.selected_note_offset = 4
    dialog.accept = lambda: None

    dialog._save()

    assert emitted == [("q w e r", 4)]
    dialog.deleteLater()
    app.processEvents()



def test_timed_note_editor_lists_notes_not_release_events():
    from astrakeys_core.notes import TIMED_MARKER

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    song = (
        TIMED_MARKER
        + "q {0ms press} q {250ms release} w {300ms press} w {500ms release}"
    )
    dialog = SongNotesEditorDialog(song, translate=AstraKeys.tr)

    assert dialog.note_list.count() == 2
    assert dialog.note_list.item(0).data(QtCore.Qt.ItemDataRole.UserRole) == len(TIMED_MARKER)
    assert dialog.note_list.item(1).data(QtCore.Qt.ItemDataRole.UserRole) > len(TIMED_MARKER)

    dialog.deleteLater()
    app.processEvents()


def test_timed_note_editor_cursor_maps_to_the_matching_playback_event():
    from astrakeys_core.notes import TIMED_MARKER

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    song = (
        TIMED_MARKER
        + "q {0ms press} q {250ms release} w {300ms press} w {500ms release}"
    )
    offset = len(TIMED_MARKER) + song[len(TIMED_MARKER):].index("w {300ms press}")

    assert AstraKeys.BotGUI._timed_playback_event_index(song, offset) == 2

    app.processEvents()

def test_timed_note_editor_rejects_empty_body_without_saving_marker_only_song(
    monkeypatch,
):
    from astrakeys_core.notes import TIMED_MARKER

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    warnings = []
    emitted = []
    dialog = SongNotesEditorDialog(
        TIMED_MARKER + "q {0ms press} q {250ms release}",
        translate=AstraKeys.tr,
    )
    dialog.song_saved.connect(
        lambda content, offset: emitted.append((content, offset))
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *args: warnings.append(args),
    )
    dialog.editor.clear()
    dialog._save()

    assert emitted == []
    assert len(warnings) == 1
    assert dialog.result() == QtWidgets.QDialog.DialogCode.Rejected

    dialog.deleteLater()
    app.processEvents()


def test_save_flushes_note_list_debounce_and_tracks_same_note_after_insert():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = SongNotesEditorDialog("q w e", translate=AstraKeys.tr)
    emitted = []
    dialog.song_saved.connect(
        lambda content, offset: emitted.append((content, offset))
    )

    dialog.note_list.setCurrentRow(1)
    assert dialog.selected_note_offset == 2

    # Save immediately, before the 250 ms note-list rebuild timer can fire.
    dialog.editor.setPlainText("q x w e")
    dialog._save()

    assert emitted == [("q x w e", 4)]

    dialog.deleteLater()
    app.processEvents()


def test_note_list_uses_timed_event_mode_when_user_enters_timed_notation():
    from astrakeys_core.notes import TIMED_MARKER

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = SongNotesEditorDialog("q w", translate=AstraKeys.tr)
    dialog.editor.setPlainText(
        "q {0ms press} q {200ms release} w {300ms press} w {500ms release}"
    )
    dialog._rebuild_notes_list()

    assert dialog.note_list.count() == 2
    assert dialog.note_list.item(0).text().endswith("q")
    assert dialog.note_list.item(1).text().endswith("w")
    assert dialog._source_prefix == len(TIMED_MARKER)

    dialog.deleteLater()
    app.processEvents()


def test_open_song_notes_editor_passes_translator_to_dialog(monkeypatch):
    from types import SimpleNamespace

    captured = {}

    class FakeSignal:
        def connect(self, callback):
            self.callback = callback

    class FakeDialog:
        def __init__(self, song, parent=None, *, translate):
            captured["song"] = song
            captured["parent"] = parent
            captured["translate"] = translate
            self.seek_requested = FakeSignal()
            self.song_saved = FakeSignal()

        def exec(self):
            captured["executed"] = True

    monkeypatch.setattr(AstraKeys, "SongNotesEditorDialog", FakeDialog)
    host = SimpleNamespace(
        song_list=SimpleNamespace(currentRow=lambda: 0),
        bot=SimpleNamespace(playlist=[("Example", "q w e")], song_index=0),
    )

    AstraKeys.BotGUI.open_song_notes_editor(host)

    assert captured["song"] == "q w e"
    assert captured["parent"] is host
    assert callable(captured["translate"])
    assert captured["executed"] is True


def test_failed_note_edit_save_restores_current_song_cursor_and_progress(monkeypatch):
    from types import SimpleNamespace

    class FakeItem:
        def __init__(self, value):
            self.value = value

        def setData(self, _role, value):
            self.value = value

    item = FakeItem("q w e")
    warnings = []
    bot = SimpleNamespace(
        playlist=[("Current", "q w e")],
        song_index=0,
        song="q w e",
        note_index=5,
        playback_start_index=2,
        progress=60,
        frozen_note_index=4,
        playing=False,
        is_playback=False,
        release_all=lambda: None,
        _reset_ctrl_state=lambda: None,
        _timed_playback_event_index=lambda _song, _offset: 99,
    )
    host = SimpleNamespace(
        bot=bot,
        song_list=SimpleNamespace(item=lambda _index: item),
        _save_playlist_silent=lambda: False,
        _timed_playback_event_index=lambda _song, _offset: 99,
        refresh=lambda: None,
    )
    monkeypatch.setattr(
        AstraKeys.QtWidgets.QMessageBox,
        "warning",
        lambda *args: warnings.append(args),
    )

    result = AstraKeys.BotGUI._save_edited_song(host, 0, "q w e r", 8)

    assert result is False
    assert bot.playlist == [("Current", "q w e")]
    assert bot.song == "q w e"
    assert (
        bot.note_index,
        bot.playback_start_index,
        bot.progress,
        bot.frozen_note_index,
    ) == (5, 2, 60, 4)
    assert item.value == "q w e"
    assert len(warnings) == 1

