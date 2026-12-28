from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtTest, QtWidgets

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

def test_composer_ctrl_click_toggles_multiple_note_selection():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.resize(1000, 800)
    editor.show()
    editor._add_from_keyboard("q", QtCore.Qt.KeyboardModifier.NoModifier)
    editor._add_from_keyboard("e", QtCore.Qt.KeyboardModifier.NoModifier)
    app.processEvents()

    q_point = QtCore.QPoint(
        editor.roll.LEFT + 8,
        editor.roll.TOP + editor.roll._rows["q"] * editor.roll.ROW_HEIGHT + 5,
    )
    e_point = QtCore.QPoint(
        editor.roll.LEFT + editor.roll.STEP_WIDTH + 8,
        editor.roll.TOP + editor.roll._rows["e"] * editor.roll.ROW_HEIGHT + 5,
    )

    QtTest.QTest.mouseClick(
        editor.roll,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
        q_point,
    )
    assert editor.selected_indices == [0]

    QtTest.QTest.mouseClick(
        editor.roll,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.ControlModifier,
        e_point,
    )
    assert editor.selected_indices == [0, 1]
    assert editor.selected_index == 1
    assert not editor.duration_spin.isEnabled()

    editor.deleteLater()
    app.processEvents()


def test_composer_copies_and_pastes_selected_group_preserving_relative_timing():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.notes = [
        {"key": "q", "start": 0.0, "duration": 0.5},
        {"key": "e", "start": 1.0, "duration": 1.5},
    ]
    editor.next_step = 0.0
    editor._render()

    editor._select_notes([0, 1], primary_index=1)
    editor.copy_selected()

    assert editor._clipboard == [
        {"key": "q", "offset": 0.0, "duration": 0.5},
        {"key": "e", "offset": 1.0, "duration": 1.5},
    ]

    editor.paste_note()

    assert editor.notes[2:] == [
        {"key": "q", "start": 2.5, "duration": 0.5},
        {"key": "e", "start": 3.5, "duration": 1.5},
    ]
    assert editor.selected_indices == [2, 3]
    assert editor.selected_index == 3
    assert editor.next_step == 5.0

    editor.undo()
    assert len(editor.notes) == 2
    assert editor.selected_indices == [0, 1]
    editor.redo()
    assert len(editor.notes) == 4
    assert editor.selected_indices == [2, 3]

    editor.deleteLater()
    app.processEvents()


def test_composer_group_move_is_one_undoable_transaction():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.notes = [
        {"key": "q", "start": 0.0, "duration": 0.5},
        {"key": "e", "start": 1.0, "duration": 0.75},
    ]
    editor._select_notes([0, 1], primary_index=0)

    editor._begin_note_drag(0)
    editor._move_notes([
        (0, 0.5, "w"),
        (1, 1.5, "r"),
    ])
    editor._end_note_drag()

    assert [(note["start"], note["key"]) for note in editor.notes] == [
        (0.5, "w"),
        (1.5, "r"),
    ]
    assert len(editor._undo_stack) == 1

    editor.undo()
    assert [(note["start"], note["key"]) for note in editor.notes] == [
        (0.0, "q"),
        (1.0, "e"),
    ]
    assert editor.selected_indices == [0, 1]

    editor.delete_selected()
    assert editor.notes == []
    editor.undo()
    assert len(editor.notes) == 2
    assert editor.selected_indices == [0, 1]

    editor.deleteLater()
    app.processEvents()


def test_composer_group_move_rejects_all_notes_when_candidate_overlaps():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.notes = [
        {"key": "q", "start": 0.0, "duration": 1.0},
        {"key": "e", "start": 1.0, "duration": 1.0},
    ]
    editor._select_notes([0, 1], primary_index=0)
    undo_depth = len(editor._undo_stack)

    editor._move_notes([
        (0, 0.5, "q"),
        (1, 0.5, "q"),
    ])

    assert editor.notes == [
        {"key": "q", "start": 0.0, "duration": 1.0},
        {"key": "e", "start": 1.0, "duration": 1.0},
    ]
    assert len(editor._undo_stack) == undo_depth
    assert editor.status_label.text() == "composer.same_key_overlap"

    editor.deleteLater()
    app.processEvents()

def test_composer_group_drag_uses_one_shared_delta_for_off_grid_notes():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.notes = [
        {"key": "q", "start": 0.1, "duration": 0.05},
        {"key": "e", "start": 1.25, "duration": 0.5},
    ]
    editor._select_notes([0, 1], primary_index=0)

    updates = []
    editor.roll.notes_dragged.connect(updates.extend)
    editor.roll._drag_context = (
        [0, 1],
        QtCore.QPointF(0.0, 0.0),
        [(0, 0.1, "q"), (1, 1.25, "e")],
    )
    event = QtGui.QMouseEvent(
        QtCore.QEvent.Type.MouseMove,
        QtCore.QPointF(13.0, 0.0),
        QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )
    editor.roll.mouseMoveEvent(event)

    assert updates == [(0, 0.35, "q"), (1, 1.5, "e")]
    assert updates[1][1] - updates[0][1] == 1.15

    editor.deleteLater()
    app.processEvents()

def test_composer_quantizes_selected_notes_as_one_undoable_edit():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.notes = [
        {"key": "q", "start": 0.12, "duration": 0.4},
        {"key": "w", "start": 0.63, "duration": 0.7},
        {"key": "e", "start": 1.11, "duration": 0.2},
    ]
    editor._select_notes([0, 1], primary_index=1)

    assert editor.quantize_notes() is True
    assert editor.notes == [
        {"key": "q", "start": 0.0, "duration": 0.4},
        {"key": "w", "start": 0.75, "duration": 0.7},
        {"key": "e", "start": 1.11, "duration": 0.2},
    ]
    assert editor.next_step == 0.75
    assert len(editor._undo_stack) == 1
    assert editor.status_label.text() == "composer.quantized"

    editor.undo()
    assert [note["start"] for note in editor.notes] == [0.12, 0.63, 1.11]
    assert editor.selected_indices == [0, 1]

    editor.redo()
    assert [note["start"] for note in editor.notes] == [0.0, 0.75, 1.11]
    assert editor.selected_indices == [0, 1]

    editor.deleteLater()
    app.processEvents()


def test_composer_quantizes_all_notes_when_no_selection_exists():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.notes = [
        {"key": "q", "start": 0.13, "duration": 0.1},
        {"key": "w", "start": 0.62, "duration": 0.1},
    ]
    editor._render()

    assert editor.selected_indices == []
    assert editor.quantize_notes() is True
    assert [note["start"] for note in editor.notes] == [0.25, 0.5]
    assert editor.status_label.text() == "composer.quantized"

    editor.deleteLater()
    app.processEvents()


def test_composer_quantize_rejects_new_same_key_overlap_without_history():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.notes = [
        {"key": "q", "start": 0.24, "duration": 0.3},
        # Uppercase Q is the Shift alias of the same physical Q key.
        {"key": "Q", "start": 0.56, "duration": 0.1},
    ]
    editor._render()
    original = [dict(note) for note in editor.notes]
    history_size = len(editor._undo_stack)

    assert editor.quantize_notes() is False
    assert editor.notes == original
    assert len(editor._undo_stack) == history_size
    assert editor.status_label.text() == "composer.same_key_overlap"

    editor.deleteLater()
    app.processEvents()


def test_composer_quantize_is_a_no_op_when_notes_are_already_aligned():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    editor = CompositionEditorWidget(translate=_translate)
    editor.notes = [
        {"key": "q", "start": 0.25, "duration": 0.5},
        {"key": "w", "start": 0.5, "duration": 0.5},
    ]
    editor._render()

    assert editor.quantize_notes() is False
    assert editor._undo_stack == []
    assert editor.status_label.text() == "composer.quantize_unchanged"

    editor.deleteLater()
    app.processEvents()

