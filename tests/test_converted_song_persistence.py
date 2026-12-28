from __future__ import annotations

from types import SimpleNamespace

from PyQt6 import QtWidgets

import AstraKeys
from astrakeys_ui.playlist_controller import PlaylistController


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _host(existing, *, save_result):
    calls = []
    bot = SimpleNamespace(
        playlist=list(existing),
        song_index=0,
        song_name=existing[0][0] if existing else "",
        song=existing[0][1] if existing else "",
        note_index=5,
        frozen_note_index=3,
        playback_start_index=2,
        progress=60,
        playing=True,
        is_playback=True,
        current_transpose=0,
        initial_transpose=0,
        sanitize_song=lambda content: str(content or ""),
        _log_play_end=lambda: calls.append("log_end"),
        stop_playback=lambda: (
            calls.append("stop_playback"),
            setattr(bot, "is_playback", False),
        ),
        _reset_ctrl_state=lambda: calls.append("reset_ctrl"),
        _apply_song_profile=lambda: calls.append("profile"),
        _handle_transpose=lambda _target: calls.append("transpose"),
    )
    host = SimpleNamespace(
        bot=bot,
        _save_playlist_silent=lambda: calls.append(
            ("save", list(bot.playlist))
        ) or save_result,
        refresh_list=lambda: calls.append("refresh_list"),
        trainer_panel=SimpleNamespace(
            refresh_songs=lambda: calls.append("refresh_trainer")
        ),
        song_input=SimpleNamespace(clear=lambda: calls.append("clear_input")),
        refresh=lambda: calls.append("refresh"),
        _apply_profile_to_ui=lambda: calls.append("apply_profile_ui"),
        status_label=SimpleNamespace(setText=lambda value: calls.append(("status", value))),
        _song_display_cache="stale",
        _song_display_last_pos=5,
        calls=calls,
    )
    host.playlist_controller = PlaylistController(
        host,
        translate=lambda key, **values: key.format(**values) if values else key,
        backup_playlist=lambda: calls.append("backup"),
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )
    return host


def test_converted_song_does_not_change_playlist_or_active_song_when_save_fails(
    monkeypatch,
):
    _app()
    warnings = []
    monkeypatch.setattr(
        AstraKeys.QtWidgets.QMessageBox,
        "warning",
        lambda *args: warnings.append(args),
    )
    monkeypatch.setattr(
        AstraKeys,
        "tr",
        lambda key, **values: key.format(**values) if values else key,
    )
    original = [("Current", "q w e")]
    host = _host(original, save_result=False)

    result = AstraKeys.BotGUI._add_converted_song(
        host, "r t y", "Imported MIDI"
    )

    assert result is False
    assert host.bot.playlist == original
    assert (host.bot.song_name, host.bot.song) == original[0]
    assert (
        host.bot.song_index,
        host.bot.note_index,
        host.bot.frozen_note_index,
        host.bot.playback_start_index,
        host.bot.progress,
    ) == (0, 5, 3, 2, 60)
    assert host._song_display_cache == "stale"
    assert host._song_display_last_pos == 5
    assert host.calls == [
        ("save", [("Current", "q w e"), ("Imported MIDI", "r t y")]),
        "refresh_list",
    ]
    assert len(warnings) == 1
    assert warnings[0][2] == "playlist.save_failed"


def test_new_converted_song_becomes_active_only_after_successful_save(monkeypatch):
    _app()
    monkeypatch.setattr(
        AstraKeys,
        "tr",
        lambda key, **values: key.format(**values) if values else key,
    )
    host = _host([("Current", "q w e")], save_result=True)

    result = AstraKeys.BotGUI._add_converted_song(
        host, "r t y", "Imported MIDI"
    )

    assert result is True
    assert host.bot.playlist == [
        ("Current", "q w e"),
        ("Imported MIDI", "r t y"),
    ]
    assert (host.bot.song_index, host.bot.song_name, host.bot.song) == (
        1, "Imported MIDI", "r t y"
    )
    assert (
        host.bot.note_index,
        host.bot.frozen_note_index,
        host.bot.playback_start_index,
        host.bot.progress,
    ) == (0, 0, 0, 0)
    assert host._song_display_cache is None
    assert host._song_display_last_pos == -1
    assert host.calls == [
        ("save", [("Current", "q w e"), ("Imported MIDI", "r t y")]),
        "log_end",
        "stop_playback",
        "reset_ctrl",
        "profile",
        "apply_profile_ui",
        "refresh_list",
        "refresh_trainer",
        "clear_input",
        "refresh",
        ("status", "converter.added"),
    ]
    assert host.bot.playing is False
    assert host.bot.is_playback is False
