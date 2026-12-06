from astrakeys_core.notes import (
    TRANSPOSE_END,
    TRANSPOSE_START,
    next_note_position,
    previous_note_position,
)


def test_next_note_position_moves_over_single_notes_chords_and_transpose_blocks():
    song = "q[we]r" + TRANSPOSE_START + "-2" + TRANSPOSE_END + "t"

    assert next_note_position(song, 0) == 1
    assert next_note_position(song, 1) == 5
    assert next_note_position(song, 5) == 6
    assert next_note_position(song, 6) == 10
    assert next_note_position(song, -3) == 0
    assert next_note_position(song, len(song) + 2) == len(song) + 2


def test_next_note_position_handles_incomplete_chord_and_transpose_markers():
    assert next_note_position("[abc", 0) == 1
    assert next_note_position(TRANSPOSE_START + "-2", 0) == 1


def test_previous_note_position_skips_whitespace_and_moves_to_token_start():
    assert previous_note_position("ab   ", 5) == 1
    assert previous_note_position("a [bc] ", 7) == 2
    assert previous_note_position("x" + TRANSPOSE_START + "-2" + TRANSPOSE_END + "q", 5) == 1
    assert previous_note_position("abc", 0) == 0


def test_previous_note_position_handles_unmatched_closing_markers():
    assert previous_note_position("x]q", 2) == 1
    assert previous_note_position("x" + TRANSPOSE_END + "q", 2) == 1
