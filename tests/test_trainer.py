from __future__ import annotations

from astrakeys_core.notes import TIMED_MARKER
from astrakeys_core.trainer import TrainerSession, extract_practice_notes


def test_extract_practice_notes_reads_single_notes_and_chords():
    notes = extract_practice_notes("q [we] r")

    assert [note.keys for note in notes] == [("q",), ("w", "e"), ("r",)]


def test_extract_practice_notes_skips_timed_release_events():
    song = (
        TIMED_MARKER
        + "q {0ms press} q {120ms release} "
        + "[we] {150ms press} [we] {300ms release} r {350ms press}"
    )

    assert [note.keys for note in extract_practice_notes(song)] == [
        ("q",), ("w", "e"), ("r",)
    ]


def test_extract_practice_notes_supports_selected_fragments():
    assert [note.label for note in extract_practice_notes(
        "q w e r t", start=2, count=2
    )] == ["e", "r"]


def test_extract_practice_notes_treats_unbracketed_characters_as_separate_notes():
    assert [note.label for note in extract_practice_notes("qwe")] == ["q", "w", "e"]


def test_extract_practice_notes_treats_only_bracketed_characters_as_a_chord():
    assert [note.label for note in extract_practice_notes("[qwe]")] == ["qwe"]


def test_trainer_session_scores_single_notes_and_chords():
    session = TrainerSession(extract_practice_notes("q [we] r"))

    assert session.press("q") == "correct"
    assert session.press("w") == "partial"
    assert session.press("e") == "correct"
    assert session.press("x") == "wrong"
    assert session.press("r") == "completed"
    assert session.completed
    assert session.correct == 3
    assert session.wrong == 1
    assert session.progress == 100
    assert session.accuracy == 75


def test_trainer_session_restarts_and_does_not_score_duplicate_chord_keys():
    session = TrainerSession(extract_practice_notes("[we]"))

    assert session.press("w") == "partial"
    assert session.press("w") == "duplicate"
    assert session.press("e") == "completed"
    session.restart()

    assert session.index == 0
    assert session.correct == 0
    assert session.wrong == 0
    assert session.press("e") == "wrong"
    assert session.press("w") == "partial"
    assert session.press("e") == "completed"


def test_empty_trainer_session_is_completed_and_has_zero_progress():
    session = TrainerSession([])

    assert session.completed
    assert session.progress == 0
    assert session.press("q") == "completed"
