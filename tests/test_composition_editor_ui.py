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
