from __future__ import annotations

from astrakeys_app.playlist_service import PlaylistService


def test_add_song_sanitizes_notes_and_allocates_case_insensitive_unique_name():
    service = PlaylistService()
    playlist = [("Moon", "qwe"), ("moon (2)", "asd")]

    result = service.add_song(playlist, "MOON", "[zxc]")

    assert result.added is True
    assert result.name == "MOON (3)"
    assert result.content == "[zxc]"
    assert result.index == 2
    assert result.was_empty is False
    assert result.songs == (
        ("Moon", "qwe"),
        ("moon (2)", "asd"),
        ("MOON (3)", "[zxc]"),
    )
    assert playlist == [("Moon", "qwe"), ("moon (2)", "asd")]


def test_add_song_distinguishes_empty_content_from_duplicate_content():
    service = PlaylistService()
    playlist = [("Existing", "qwe")]

    empty = service.add_song(playlist, "Empty", "!!!")
    duplicate = service.add_song(
        playlist,
        "Copy",
        "qwe",
        reject_duplicate_content=True,
    )

    assert empty.reason == "empty"
    assert duplicate.reason == "duplicate"
    assert empty.songs == tuple(playlist)
    assert duplicate.songs == tuple(playlist)


def test_add_song_allows_duplicate_content_when_requested():
    service = PlaylistService()
    playlist = [("Original", "qwe")]

    result = service.add_song(playlist, "Copy", "qwe")

    assert result.added is True
    assert result.songs[-1] == ("Copy", "qwe")


def test_rename_song_allocates_unique_name_without_changing_content():
    service = PlaylistService()
    playlist = [("First", "qwe"), ("Second", "[asd]")]

    result = service.rename_song(playlist, 0, " second ")

    assert result is not None
    assert result.name == "second (2)"
    assert result.content == "qwe"
    assert result.songs == (("second (2)", "qwe"), ("Second", "[asd]"))
    assert playlist[0] == ("First", "qwe")


def test_rename_song_rejects_empty_or_out_of_range_requests():
    service = PlaylistService()
    playlist = [("First", "qwe")]

    assert service.rename_song(playlist, 0, "  ") is None
    assert service.rename_song(playlist, 2, "Other") is None


def test_remove_song_keeps_selected_song_when_an_earlier_row_is_removed():
    service = PlaylistService()
    playlist = [("First", "qwe"), ("Second", "asd"), ("Third", "zxc")]

    result = service.remove_song(playlist, 0, selected_index=2)

    assert result is not None
    assert result.removed_current is False
    assert result.removed_song == ("First", "qwe")
    assert result.selected_index == 1
    assert result.songs == (("Second", "asd"), ("Third", "zxc"))


def test_remove_song_selects_next_valid_row_when_current_is_removed():
    service = PlaylistService()
    playlist = [("First", "qwe"), ("Second", "asd"), ("Third", "zxc")]

    result = service.remove_song(playlist, 1, selected_index=1)

    assert result is not None
    assert result.removed_current is True
    assert result.selected_index == 1
    assert result.songs == (("First", "qwe"), ("Third", "zxc"))


def test_remove_last_song_resets_selected_index_and_invalid_index_is_ignored():
    service = PlaylistService()

    result = service.remove_song([("Only", "qwe")], 0, selected_index=0)

    assert result is not None
    assert result.songs == ()
    assert result.selected_index == 0
    assert result.removed_current is True
    assert service.remove_song([], 0, selected_index=0) is None


def test_reorder_preserves_selected_duplicate_song_nearest_to_previous_position():
    service = PlaylistService()
    current_song = ("Repeated", "qwe")
    playlist = [
        ("Repeated", "qwe"),
        ("Other", "asd"),
        ("Repeated", "qwe"),
        ("Last", "zxc"),
    ]

    result = service.reorder_playlist(playlist, current_song, previous_index=2)

    assert result.selected_index == 2
    assert result.songs == tuple(playlist)


def test_reorder_clamps_previous_selection_when_current_song_is_missing():
    service = PlaylistService()

    result = service.reorder_playlist([("One", "qwe")], ("Missing", ""), 7)

    assert result.selected_index == 0
