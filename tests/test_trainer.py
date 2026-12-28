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

    assert session.accuracy is None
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
    assert session.press("x") == "wrong"
    assert session.press("w") == "partial"
    assert session.press("e") == "completed"


def test_empty_trainer_session_is_completed_and_has_zero_progress():
    session = TrainerSession([])

    assert session.completed
    assert session.progress == 0
    assert session.accuracy is None
    assert session.press("q") == "completed"


def test_timed_practice_preserves_expected_note_onsets():
    song = (
        TIMED_MARKER
        + "q {0ms press} q {120ms release} "
        + "w {500ms press} w {700ms release}"
    )
    notes = extract_practice_notes(song)

    assert [note.label for note in notes] == ["q", "w"]
    assert [note.time_seconds for note in notes] == [0.0, 0.5]
    assert [note.duration_seconds for note in notes] == [0.12, 0.2]


def test_trainer_scores_relative_rhythm_for_timed_phrases():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER
            + "q {0ms press} q {100ms release} "
            + "w {500ms press} w {600ms release}"
        ),
        timing_tolerance_ms=100,
    )

    assert session.press("q", timestamp=10.0) == "awaiting_release"
    assert session.release("q", timestamp=10.1) == "correct"
    assert session.press("w", timestamp=10.5) == "awaiting_release"
    assert session.release("w", timestamp=10.6) == "completed"
    assert session.timing_errors_ms == [0.0]
    assert session.timing_scored == 1
    assert session.timing_accuracy == 100


def test_trainer_reduces_rhythm_score_for_late_or_early_notes():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER
            + "q {0ms press} q {100ms release} "
            + "w {500ms press} w {600ms release}"
        ),
        timing_tolerance_ms=100,
    )

    session.press("q", timestamp=10.0)
    session.release("q", timestamp=10.1)
    session.press("w", timestamp=10.2)
    session.release("w", timestamp=10.3)

    assert abs(session.last_timing_error_ms + 300.0) < 0.001
    assert len(session.timing_errors_ms) == 1
    assert abs(session.timing_errors_ms[0] + 300.0) < 0.001
    assert session.timing_scored == 1
    assert session.timing_accuracy == 0


def test_chord_timing_uses_first_key_as_the_actual_onset():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER
            + "[we] {0ms press} [we] {250ms release} "
            + "q {500ms press} q {600ms release}"
        ),
        timing_tolerance_ms=100,
    )

    assert session.press("w", timestamp=20.0) == "partial"
    assert session.press("e", timestamp=20.03) == "awaiting_release"
    assert session.release("w", timestamp=20.25) == "awaiting_release"
    assert session.release("e", timestamp=20.28) == "correct"
    assert session.press("q", timestamp=20.5) == "awaiting_release"
    assert session.release("q", timestamp=20.6) == "completed"
    assert session.timing_scored == 1
    assert session.timing_accuracy == 100


def test_plain_text_practice_does_not_claim_rhythm_scoring():
    session = TrainerSession(extract_practice_notes("q w e"))

    session.press("q", timestamp=1.0)
    session.press("w", timestamp=10.0)

    assert session.timing_accuracy is None


def test_single_timed_note_is_a_baseline_not_a_perfect_rhythm_score():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER + "q {250ms press} q {400ms release}"
        )
    )

    assert session.press("q", timestamp=12.5) == "awaiting_release"
    assert session.release("q", timestamp=12.65) == "completed"
    assert session.timing_errors_ms == []
    assert session.timing_scored == 0
    assert session.timing_accuracy is None
    assert session.last_timing_error_ms is None


def test_mixed_chord_uses_the_same_priority_order_as_playback():
    note = extract_practice_notes("[J~sd]")[0]

    assert note.keys == ("s", "J", "d")
    assert note.modifier_groups == (
        (frozenset({"ctrl"}), ("s",)),
        (frozenset({"shift"}), ("J",)),
        (frozenset(), ("d",)),
    )


def test_modifier_chord_is_split_into_ctrl_shift_then_plain_groups():
    note = extract_practice_notes("[d~sJG]")[0]

    assert note.keys == ("s", "J", "G", "d")
    assert note.modifier_groups == (
        (frozenset({"ctrl"}), ("s",)),
        (frozenset({"shift"}), ("J", "G")),
        (frozenset(), ("d",)),
    )


def test_trainer_requires_modifier_groups_in_sequence_for_impossible_chord():
    session = TrainerSession(extract_practice_notes("[d~sJG]"))

    # An unmodified note cannot be started together with Ctrl/Shift groups.
    assert session.press("d", modifiers=frozenset()) == "wrong"
    assert session.current_group == (frozenset({"ctrl"}), ("s",))

    assert session.press("s", modifiers=frozenset({"ctrl"})) == "partial"
    assert session.current_group == (frozenset({"shift"}), ("J", "G"))
    assert session.press("J", modifiers=frozenset({"shift"})) == "partial"
    assert session.press("G", modifiers=frozenset({"shift"})) == "partial"
    assert session.current_group == (frozenset(), ("d",))
    assert session.press("d", modifiers=frozenset()) == "completed"

    assert session.correct == 1
    assert session.wrong == 1


def test_trainer_rejects_correct_key_with_wrong_modifier_state():
    session = TrainerSession(extract_practice_notes("~s"))

    assert session.press("s", modifiers=frozenset()) == "wrong"
    assert session.press("s", modifiers=frozenset({"ctrl"})) == "completed"


def test_plain_uppercase_note_requires_shift_modifier():
    session = TrainerSession(extract_practice_notes("J"))

    assert session.current.modifier_groups == (
        (frozenset({"shift"}), ("J",)),
    )
    assert session.press("J", modifiers=frozenset()) == "wrong"
    assert session.press("J", modifiers=frozenset({"shift"})) == "completed"



def test_timed_practice_scores_a_note_held_within_duration_tolerance():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER
            + "q {0ms press} q {200ms release} "
            + "w {300ms press} w {500ms release}"
        )
    )

    assert session.press("q", timestamp=10.0) == "awaiting_release"
    assert session.release("q", timestamp=10.18) == "correct"
    assert session.correct == 1

    assert session.press("w", timestamp=10.3) == "awaiting_release"
    assert session.release("w", timestamp=10.48) == "completed"
    assert session.duration_accuracy == 90


def test_timed_practice_retries_when_note_hold_duration_is_outside_85_percent():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER + "q {0ms press} q {200ms release}"
        )
    )

    assert session.press("q", timestamp=5.0) == "awaiting_release"
    assert session.release("q", timestamp=5.1) == "wrong_duration"
    assert session.correct == 0
    assert session.wrong == 1
    assert session.index == 0
    assert session.duration_accuracy == 50

    assert session.press("q", timestamp=6.0) == "awaiting_release"
    assert session.release("q", timestamp=6.18) == "completed"
    assert session.correct == 1


def test_timed_chord_requires_each_key_to_be_released_before_completion():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER
            + "[we] {0ms press} [we] {200ms release}"
        )
    )

    assert session.press("w", timestamp=10.0) == "partial"
    assert session.press("e", timestamp=10.02) == "awaiting_release"
    assert session.release("w", timestamp=10.18) == "awaiting_release"
    assert session.correct == 0
    assert session.release("e", timestamp=10.20) == "completed"
    assert session.correct == 1


def test_stopping_trainer_discards_an_incomplete_hold_attempt():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER + "q {0ms press} q {200ms release}"
        )
    )
    assert session.press("q", timestamp=1.0) == "awaiting_release"
    session.cancel_pending()
    assert session.release("q", timestamp=1.2) == "ignored"
    assert session.correct == 0



def test_timed_practice_rejects_a_note_held_too_long():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER + "q {0ms press} q {200ms release}"
        )
    )

    assert session.press("q", timestamp=1.0) == "awaiting_release"
    assert session.release("q", timestamp=1.24) == "wrong_duration"
    assert session.wrong == 1
    assert session.duration_accuracy == 80



def test_trainer_session_records_wrong_keys_and_wrong_modifiers():
    session = TrainerSession(extract_practice_notes("q ~s"))

    assert session.press("x", modifiers=frozenset()) == "wrong"
    assert session.mistakes[-1].kind == "wrong_key"
    assert session.mistakes[-1].note_number == 1
    assert session.mistakes[-1].expected == "q"
    assert session.mistakes[-1].actual == "x"

    assert session.press("q", modifiers=frozenset({"shift"})) == "wrong"
    assert session.mistakes[-1].kind == "wrong_modifier"
    assert session.mistakes[-1].expected == "q"
    assert session.mistakes[-1].actual == "Shift+q"

    assert session.press("q", modifiers=frozenset()) == "correct"
    assert session.press("s", modifiers=frozenset()) == "wrong"
    assert session.mistakes[-1].note_number == 2
    assert session.mistakes[-1].kind == "wrong_modifier"
    assert session.mistakes[-1].expected == "Ctrl+s"
    assert session.mistakes[-1].actual == "s"

    assert session.press("s", modifiers=frozenset({"ctrl"})) == "completed"
    assert len(session.mistakes) == 3

    session.restart()
    assert session.mistakes == []


def test_trainer_session_records_relative_rhythm_errors_for_review():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER
            + "q {0ms press} q {100ms release} "
            + "w {500ms press} w {600ms release}"
        ),
        timing_tolerance_ms=100,
    )

    assert session.press("q", timestamp=10.0) == "awaiting_release"
    assert session.release("q", timestamp=10.1) == "correct"
    assert session.press("w", timestamp=10.2) == "awaiting_release"
    assert session.release("w", timestamp=10.3) == "completed"

    mistake = session.mistakes[-1]
    assert mistake.kind == "timing"
    assert mistake.note_number == 2
    assert mistake.expected == "w"
    assert mistake.actual == "w"
    assert abs(mistake.error_ms + 300.0) < 0.001


def test_trainer_session_records_only_short_chord_holds_that_miss_threshold():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER + "[we] {0ms press} [we] {200ms release}"
        )
    )

    assert session.press("w", timestamp=1.0) == "partial"
    assert session.press("e", timestamp=1.01) == "awaiting_release"
    assert session.release("w", timestamp=1.1) == "awaiting_release"
    assert session.release("e", timestamp=1.2) == "wrong_duration"

    assert len(session.mistakes) == 1
    mistake = session.mistakes[0]
    assert mistake.kind == "duration"
    assert mistake.note_number == 1
    assert mistake.key == "w"
    assert mistake.expected == "we"
    assert mistake.actual == "we"
    assert mistake.expected_duration_ms == 200.0
    assert abs(mistake.actual_duration_ms - 100.0) < 0.001



def test_timed_practice_accepts_exact_85_percent_hold_duration_boundary():
    session = TrainerSession(
        extract_practice_notes(
            TIMED_MARKER + "q {0ms press} q {200ms release}"
        ),
        duration_match_threshold=85.0,
    )

    assert session.press("q", timestamp=10.0) == "awaiting_release"
    assert session.release("q", timestamp=10.17) == "completed"
    assert session.correct == 1
    assert session.wrong == 0
    assert session.duration_accuracy == 85
    assert session.mistakes == []
