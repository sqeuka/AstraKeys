from astrakeys_core.notes import parse_playback_chord


def test_single_note_assigns_pending_ctrl_to_that_note():
    parsed = parse_playback_chord("q", 0, ctrl_pending=True)

    assert parsed.chord == ("q",)
    assert parsed.no_ctrl == ()
    assert parsed.with_ctrl == ("q",)
    assert parsed.next_index == 1
    assert parsed.ctrl_pending is False


def test_chord_internal_ctrl_marker_applies_only_to_next_valid_note():
    parsed = parse_playback_chord("[q~we]", 0)

    assert parsed.chord == ("q", "e", "w")
    assert parsed.no_ctrl == ("q", "e")
    assert parsed.with_ctrl == ("w",)
    assert parsed.next_index == 6
    assert parsed.ctrl_pending is False


def test_pending_ctrl_before_chord_applies_to_every_valid_note():
    parsed = parse_playback_chord("[q~we]", 0, ctrl_pending=True)

    assert parsed.chord == ("q", "w", "e")
    assert parsed.no_ctrl == ()
    assert parsed.with_ctrl == ("q", "w", "e")
    assert parsed.next_index == 6
    assert parsed.ctrl_pending is False


def test_incomplete_chord_keeps_pending_ctrl_marker():
    parsed = parse_playback_chord("[q~we", 0, ctrl_pending=True)

    assert parsed.chord == ("[",)
    assert parsed.no_ctrl == ("[",)
    assert parsed.with_ctrl == ()
    assert parsed.next_index == 1
    assert parsed.ctrl_pending is True


def test_invalid_single_character_consumes_pending_ctrl_marker():
    parsed = parse_playback_chord("é", 0, ctrl_pending=True)

    assert parsed.chord == ()
    assert parsed.next_index == 1
    assert parsed.ctrl_pending is False


def test_out_of_range_index_returns_empty_token_without_consuming_ctrl_marker():
    parsed = parse_playback_chord("q", 5, ctrl_pending=True)

    assert parsed.chord == ()
    assert parsed.next_index == 5
    assert parsed.ctrl_pending is True
