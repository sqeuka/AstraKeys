from __future__ import annotations

from types import SimpleNamespace

from PyQt6 import QtWidgets

import AstraKeys
from astrakeys_ui.playlist_controller import PlaylistController


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_converted_song_does_not_mutate_active_song_when_persistence_fails(monkeypatch):
    _app()
    original_playlist = [("Current", "q w e")]
    original_state = ("Current", "q w e", 0, 5, 3, 60)
    warnings = []
    calls = []

    bot = SimpleNamespace(
        playlist=list(original_playlist),
        song_index=0,
        song_name="Current",
        song="q w e",
        note_index=5,
        frozen_note_index=3,
        progress=60,
        sanitize_song=lambda value: str(value or ""),
    )
    host = SimpleNamespace(
        bot=bot,
        _save_playlist_silent=lambda: False,
        refresh_list=lambda: calls.append("refresh_list"),
    )
    host.playlist_controller = PlaylistController(
        host,
        translate=lambda key, **values: key.format(**values) if values else key,
        backup_playlist=lambda: calls.append("backup"),
        save_draft=lambda _value: None,
        playlist_file="playlist.json",
    )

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

    result = AstraKeys.BotGUI._add_converted_song(
        host,
        "r t y",
        "Imported MIDI",
    )

    assert result is False
    assert bot.playlist == original_playlist
    assert (
        bot.song_name,
        bot.song,
        bot.song_index,
        bot.note_index,
        bot.frozen_note_index,
        bot.progress,
    ) == original_state
    assert calls == ["refresh_list"]
    assert len(warnings) == 1
