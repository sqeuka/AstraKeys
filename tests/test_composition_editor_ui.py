from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from astrakeys_core.notes import TIMED_MARKER, parse_timed_note_text
from astrakeys_ui.composition_editor import (
    CompositionEditorWidget,
    PianoKeyboardWidget,
)


def _translate(message, **values):
    return message.format(**values) if values else message


def test_piano_keyboard_builds_mapped_white_and_black_keys():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    keyboard = PianoKeyboardWidget()

    assert keyboard._white
    assert keyboard._black_rects
    assert keyboard.sizeHint().width() > 500

    keyboard.deleteLater()
    app.processEvents()


def test_composer_adds_notes_and_creates_timed_song():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    created = []
    editor.composition_created.connect(
        lambda content, name: created.append((content, name))
    )

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.ControlModifier)
    editor._add_from_keyboard("e", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._add_from_keyboard("w", QtCore.Qt.KeyboardModifier.NoModifier)
    editor.create_song()

    assert len(created) == 1
    content, name = created[0]
    assert name
    assert content.startswith(TIMED_MARKER)
    parsed = parse_timed_note_text(content[len(TIMED_MARKER):])
    assert parsed is not None
    presses = [event for event in parsed if event["action"] == "press"]
    assert [(event["key"], event["time"]) for event in presses] == [
        ("e", 0.0), ("q", 0.0), ("w", 0.5)
    ]

    editor.deleteLater()
    app.processEvents()


def test_composer_undo_delete_and_clear_preserve_model_state():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._add_from_keyboard("w", QtCore.Qt.KeyboardModifier.NoModifier)
    assert len(editor.notes) == 2

    editor.delete_selected()
    assert len(editor.notes) == 1

    editor.undo()
    assert len(editor.notes) == 2

    editor.clear()
    assert editor.notes == []
    assert editor.next_step == 0

    editor.deleteLater()
    app.processEvents()


def test_composer_can_edit_selected_note_duration_and_drag_notes():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor.duration_spin.setValue(1.5)
    assert editor.notes[0]["duration"] == 1.5

    editor._move_note(0, 0.75, "w")
    assert editor.notes[0] == {
        "key": "w",
        "start": 0.75,
        "duration": 1.5,
    }
    assert editor.next_step == 0.75

    editor._select_step(1.25)
    assert editor.next_step == 1.25

    editor.deleteLater()
    app.processEvents()


def test_composer_rejects_adding_the_same_key_while_it_is_held():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.ControlModifier)
    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.ControlModifier)

    assert len(editor.notes) == 1
    assert editor.status_label.text() == "composer.same_key_overlap"

    editor.deleteLater()
    app.processEvents()


def test_composer_rejects_adding_shifted_alias_while_base_key_is_held():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.ControlModifier)
    editor._add_from_keyboard("Q", QtCore.Qt.KeyboardModifier.ControlModifier)

    assert len(editor.notes) == 1
    assert editor.status_label.text() == "composer.same_key_overlap"

    editor.deleteLater()
    app.processEvents()


def test_composer_rejects_dragging_a_note_into_another_same_key_interval():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)

    # Move the second note back so its interval collides with the first.
    editor._move_note(1, 0.5, "q")

    assert editor.notes[1]["start"] == 1.0
    assert editor.status_label.text() == "composer.same_key_overlap"

    editor.deleteLater()
    app.processEvents()


def test_composer_rejects_extending_duration_into_a_same_key_note():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._select_note(0)

    editor.duration_spin.setValue(1.5)

    assert editor.notes[0]["duration"] == 1.0
    assert editor.duration_spin.value() == 1.0
    assert editor.status_label.text() == "composer.same_key_overlap"

    editor.deleteLater()
    app.processEvents()


def test_composer_requests_mid_export_with_notes_tempo_and_path(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor.bpm_spin.setValue(137)

    requested = []
    editor.save_midi_requested.connect(
        lambda notes, bpm, path: requested.append((notes, bpm, path))
    )
    monkeypatch.setattr(
        QtWidgets.QFileDialog,
        "getSaveFileName",
        lambda *_args: ("/tmp/my-composition", "MIDI files (*.mid)"),
    )

    editor.save_midi()

    assert requested == [(
        [{"key": "q", "start": 0, "duration": 1.0}],
        137,
        "/tmp/my-composition.mid",
    )]
    editor.deleteLater()
    app.processEvents()



def test_composer_redo_restores_undone_changes_and_new_edit_clears_redo():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._add_from_keyboard("w", QtCore.Qt.KeyboardModifier.NoModifier)
    assert len(editor.notes) == 2

    editor.undo()
    assert [note["key"] for note in editor.notes] == ["q"]
    assert editor.redo_btn.isEnabled()

    editor.redo()
    assert [note["key"] for note in editor.notes] == ["q", "w"]
    assert not editor.redo_btn.isEnabled()

    editor.undo()
    editor._add_from_keyboard("e", QtCore.Qt.KeyboardModifier.NoModifier)
    assert [note["key"] for note in editor.notes] == ["q", "e"]
    assert not editor.redo_btn.isEnabled()

    editor.deleteLater()
    app.processEvents()


def test_composer_copies_and_pastes_selected_note_adjacent_to_it():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._select_note(0)
    editor.copy_selected()

    assert editor._clipboard == {
        "key": "q",
        "start": 0,
        "duration": 1.0,
    }
    assert editor.paste_btn.isEnabled()

    editor.paste_note()

    assert editor.notes == [
        {"key": "q", "start": 0, "duration": 1.0},
        {"key": "q", "start": 1.0, "duration": 1.0},
    ]
    assert editor.selected_index == 1
    assert editor.next_step == 2.0

    editor.undo()
    assert len(editor.notes) == 1
    editor.redo()
    assert len(editor.notes) == 2

    editor.deleteLater()
    app.processEvents()


def test_composer_rejects_pasting_a_clipboard_note_into_an_overlapping_interval():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor.copy_selected()
    editor._select_step(0)
    undo_depth = len(editor._undo_stack)
    editor.paste_note()

    assert len(editor.notes) == 1
    assert len(editor._undo_stack) == undo_depth
    assert editor.status_label.text() == "composer.same_key_overlap"

    editor.deleteLater()
    app.processEvents()


def test_composer_shows_clear_clipboard_feedback_when_paste_is_used_without_copy():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    assert editor.paste_btn.isEnabled() is False
    editor.paste_note()

    assert editor.notes == []
    assert editor.status_label.text() == "composer.clipboard_empty"

    editor.deleteLater()
    app.processEvents()



def test_composer_undo_and_redo_restore_selected_note_duration():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._select_note(0)
    editor.duration_spin.setValue(1.5)

    assert editor.notes[0]["duration"] == 1.5
    assert editor.duration_spin.value() == 1.5

    editor.undo()

    assert editor.notes[0]["duration"] == 1.0
    assert editor.selected_index == 0
    assert editor.duration_spin.value() == 1.0

    editor.redo()

    assert editor.notes[0]["duration"] == 1.5
    assert editor.selected_index == 0
    assert editor.duration_spin.value() == 1.5

    editor.deleteLater()
    app.processEvents()

def test_composer_grid_controls_note_snapping_and_short_durations():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)

    assert editor.grid_combo.currentText() == "1/16"
    assert editor.roll.snap_beats == 0.25

    editor.grid_combo.setCurrentIndex(editor.grid_combo.findData(0.125))
    assert editor.roll.snap_beats == 0.125
    assert editor.roll._snap_beat(-0.31) == -0.25
    assert editor.duration_spin.singleStep() == 0.125
    assert editor.duration_spin.minimum() == 0.125

    editor._select_step(0.31)
    assert editor.next_step == 0.25
    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    assert editor.notes[0]["start"] == 0.25
    assert editor.next_step == 1.25

    editor._move_note(0, 0.37, "w")
    assert editor.notes[0]["start"] == 0.375
    assert editor.notes[0]["key"] == "w"

    editor.duration_spin.setValue(0.125)
    assert editor.notes[0]["duration"] == 0.125

    editor.deleteLater()
    app.processEvents()


def test_composer_paste_snaps_forward_without_overlapping_selected_note():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.grid_combo.setCurrentIndex(editor.grid_combo.findData(0.125))

    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._select_note(0)
    editor.duration_spin.setValue(0.3)
    editor.copy_selected()
    editor.paste_note()

    assert editor.notes[1]["start"] == 0.375
    assert editor.notes[1]["start"] >= (
        editor.notes[0]["start"] + editor.notes[0]["duration"]
    )

    editor.deleteLater()
    app.processEvents()

def test_composer_timeline_keeps_long_compositions_visible_and_scrollable():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.resize(1000, 800)
    editor.show()
    app.processEvents()

    editor.notes = [{"key": "q", "start": 300.0, "duration": 0.5}]
    editor.next_step = 300.5
    editor._render()

    assert editor.roll.steps == 301
    assert editor.roll.minimumSizeHint().width() > (
        editor.roll.LEFT + 256 * editor.roll.STEP_WIDTH
    )
    assert editor.roll._note_starts == [300.0]
    assert editor.roll_scroll.horizontalScrollBar().maximum() > 0

    editor.deleteLater()
    app.processEvents()

