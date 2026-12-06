from astrakeys_ui.status_display import build_status_metadata


def test_full_status_metadata_combines_player_state_in_one_readable_line():
    assert build_status_metadata(
        mode="With delays",
        transpose=3,
        speed=1.125,
        auto_mode="NO PEDAL",
    ) == "With delays · TR +3 · 1.12× · NO PEDAL"


def test_compact_status_metadata_hides_secondary_controls_in_lite():
    assert build_status_metadata(
        mode="With delays",
        transpose=-2,
        speed=0.75,
        auto_mode="PEDAL",
        compact=True,
    ) == "TR -2"


def test_status_metadata_handles_missing_mode_and_invalid_speed():
    assert build_status_metadata(
        mode="",
        transpose=0,
        speed="not-a-number",
        auto_mode="",
    ) == "TR +0 · 1.00×"
