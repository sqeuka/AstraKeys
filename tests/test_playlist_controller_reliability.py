from __future__ import annotations

from types import SimpleNamespace

from PyQt6 import QtCore, QtWidgets

from astrakeys_ui.playlist_controller import PlaylistController


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _tr(message, **values):
    return message.format(**values) if values else message


def _controller(host, **kwargs):
    controller = PlaylistController(
        host,
        translate=_tr,
        backup_playlist=kwargs.get("backup_playlist", lambda: None),
        save_draft=kwargs.get("save_draft", lambda _text: None),
        playlist_file="playlist.json",
    )
    host._apply_local_playlist_filter = controller._apply_local_playlist_filter
    return controller


def test_refresh_list_restores_playlist_content_selection_and_drag_mode():
    _app()
    host = SimpleNamespace(
        bot=SimpleNamespace(
            playlist=[("First", "q"), ("Second", "[we]")],
            song_index=1,
        ),
        song_list=QtWidgets.QListWidget(),
        local_search_input=QtWidgets.QLineEdit(),
        local_playlist_count=QtWidgets.QLabel(),
        _local_playlist_search_names=[],
    )
    controller = _controller(host)

    controller.refresh_list()

    assert host.song_list.count() == 2
    assert host.song_list.item(0).text() == "First"
    assert host.song_list.item(0).data(QtCore.Qt.ItemDataRole.UserRole) == "q"
    assert host.song_list.item(1).data(QtCore.Qt.ItemDataRole.UserRole) == "[we]"
    assert host.song_list.currentRow() == 1
    assert host.song_list.dragDropMode() == QtWidgets.QAbstractItemView.DragDropMode.InternalMove
    assert host.local_playlist_count.text() == "playlist.local_count"


def test_filter_hides_nonmatching_rows_disables_drag_and_clears_hidden_selection():
    _app()
    host = SimpleNamespace(
        bot=SimpleNamespace(playlist=[("Alpha", "q"), ("Beta", "w"), ("Gamma", "e")], song_index=0),
        song_list=QtWidgets.QListWidget(),
        local_search_input=QtWidgets.QLineEdit(),
        local_playlist_count=QtWidgets.QLabel(),
        _local_playlist_search_names=["alpha", "beta", "gamma"],
    )
    host.song_list.addItems(["Alpha", "Beta", "Gamma"])
    host.song_list.setCurrentRow(0)
    controller = _controller(host)
    host.local_search_input.setText("be")

    controller._apply_local_playlist_filter()

    assert host.song_list.item(0).isHidden()
    assert not host.song_list.item(1).isHidden()
    assert host.song_list.item(2).isHidden()
    assert host.song_list.currentRow() == -1
    assert host.song_list.dragDropMode() == QtWidgets.QAbstractItemView.DragDropMode.NoDragDrop
    assert host.local_playlist_count.text() == "playlist.local_count"


def test_song_selection_stops_previous_playback_resets_position_and_applies_profile():
    calls = []
    bot = SimpleNamespace(
        playlist=[("One", "q"), ("Two", "w")],
        song_index=0,
        song_name="One",
        song="q",
        is_playback=True,
        playing=True,
        note_index=5,
        frozen_note_index=3,
        progress=60,
        playback_start_index=4,
        current_transpose=3,
        initial_transpose=0,
        _log_play_end=lambda: calls.append("log_end"),
        stop_playback=lambda: calls.append("stop"),
        _reset_ctrl_state=lambda: calls.append("reset_ctrl"),
        _apply_song_profile=lambda: calls.append("profile"),
        _handle_transpose=lambda target: calls.append(("transpose", target)),
    )
    host = SimpleNamespace(bot=bot, _apply_profile_to_ui=lambda: calls.append("ui"))
    controller = _controller(host)

    controller._on_song_selected(1)

    assert bot.song_index == 1
    assert (bot.song_name, bot.song) == ("Two", "w")
    assert (bot.note_index, bot.frozen_note_index, bot.progress, bot.playback_start_index) == (0, 0, 0, 0)
    assert bot.playing is False
    assert calls == [
        "log_end", "stop", "reset_ctrl", "profile", ("transpose", 0), "ui"
    ]


def test_rebuild_playlist_preserves_current_song_across_reorder_and_saves():
    _app()
    saved = []
    filtered = []
    new_items = [("Second", "w"), ("First", "q")]
    bot = SimpleNamespace(
        playlist=[("First", "q"), ("Second", "w")],
        song_index=1,
        song_name="Second",
        song="w",
        playlist_service=SimpleNamespace(
            reorder_playlist=lambda songs, current, old_index: SimpleNamespace(
                songs=list(songs), selected_index=songs.index(current)
            )
        ),
    )
    host = SimpleNamespace(
        bot=bot,
        playlist_service=bot.playlist_service,
        song_list=QtWidgets.QListWidget(),
        local_search_input=QtWidgets.QLineEdit(),
        local_playlist_count=QtWidgets.QLabel(),
        _local_playlist_search_names=[],
        _save_playlist_silent=lambda: (saved.append(True) or True),
        _apply_local_playlist_filter=lambda: filtered.append(True),
    )
    for name, song_text in new_items:
        item = QtWidgets.QListWidgetItem(name)
        item.setData(QtCore.Qt.ItemDataRole.UserRole, song_text)
        host.song_list.addItem(item)
    controller = _controller(host)
    host._apply_local_playlist_filter = lambda: filtered.append(True)

    controller._rebuild_playlist_from_list()

    assert bot.playlist == new_items
    assert bot.song_index == 0
    assert (bot.song_name, bot.song) == new_items[0]
    assert host._local_playlist_search_names == ["second", "first"]
    assert saved == [True]
    assert filtered == [True]


def test_handle_rows_moved_schedules_rebuild(monkeypatch):
    scheduled = []
    host = SimpleNamespace(_rebuild_playlist_from_list=lambda: None)
    controller = _controller(host)
    monkeypatch.setattr(
        QtCore.QTimer,
        "singleShot",
        lambda delay, callback: scheduled.append((delay, callback)),
    )

    controller.handle_rows_moved()

    assert scheduled == [(0, host._rebuild_playlist_from_list)]


def test_save_playlist_backs_up_before_persisting():
    calls = []
    bot = SimpleNamespace(playlist=[("Song", "q")])
    host = SimpleNamespace(
        bot=bot,
        playlist_store=SimpleNamespace(save=lambda songs: calls.append(("save", list(songs))) or True),
    )
    controller = _controller(host, backup_playlist=lambda: calls.append(("backup",)))

    assert controller._save_playlist_silent() is True
    assert calls == [("backup",), ("save", [("Song", "q")])]


def test_add_song_initializes_first_playlist_entry_and_clears_draft(monkeypatch):
    _app()
    calls = []
    bot = SimpleNamespace(
        playlist=[],
        song_index=0,
        song_name="",
        song="",
        note_index=8,
        frozen_note_index=4,
        playback_start_index=3,
        progress=50,
        _reset_ctrl_state=lambda: calls.append("reset"),
        _apply_song_profile=lambda: calls.append("profile"),
    )
    host = SimpleNamespace(
        bot=bot,
        song_input=QtWidgets.QTextEdit(),
        local_search_input=QtWidgets.QLineEdit(),
        _local_playlist_search_timer=SimpleNamespace(stop=lambda: calls.append("timer_stop")),
        refresh_list=lambda: calls.append("refresh"),
        song_list=QtWidgets.QListWidget(),
        _save_playlist_silent=lambda: (calls.append("save") or True),
    )
    host.song_input.setPlainText("q w e")
    host.playlist_service = SimpleNamespace(
        add_song=lambda songs, name, song_text: SimpleNamespace(
            reason=None, songs=[("New song", "q w e")], was_empty=True,
            name="New song", content="q w e", index=0,
        )
    )
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *args, **kwargs: ("New song", True))
    drafts = []
    controller = _controller(host, save_draft=drafts.append)

    controller.add_song()

    assert bot.playlist == [("New song", "q w e")]
    assert (bot.song_name, bot.song, bot.note_index, bot.progress) == ("New song", "q w e", 0, 0)
    assert calls == ["save", "reset", "profile", "timer_stop", "refresh"]
    assert drafts == [""]
    assert host.song_input.toPlainText() == ""

def test_add_song_cancel_keeps_draft_and_does_not_mutate_playlist(monkeypatch):
    _app()
    calls = []
    bot = SimpleNamespace(playlist=[])
    host = SimpleNamespace(
        bot=bot,
        song_input=QtWidgets.QTextEdit(),
        playlist_service=SimpleNamespace(
            add_song=lambda *_args, **_kwargs: calls.append("add")
        ),
    )
    host.song_input.setPlainText("q w e")
    monkeypatch.setattr(
        QtWidgets.QInputDialog,
        "getText",
        lambda *_args, **_kwargs: ("", False),
    )
    controller = _controller(host)

    controller.add_song()

    assert bot.playlist == []
    assert host.song_input.toPlainText() == "q w e"
    assert calls == []


def test_bulk_import_restores_previous_playlist_when_storage_raises(monkeypatch):
    _app()
    original = [("Current", "q w e")]
    calls = []
    bot = SimpleNamespace(
        playlist=list(original),
        sanitize_song=lambda value: str(value or ""),
    )

    def fail_with_unexpected_exception():
        raise KeyError("simulated bulk import persistence failure")

    host = SimpleNamespace(
        bot=bot,
        _save_playlist_silent=fail_with_unexpected_exception,
        refresh_list=lambda: calls.append("refresh"),
    )
    controller = _controller(host)
    warnings = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "warning",
        lambda *args: warnings.append(args),
    )

    result = controller._finish_bulk_import(
        [("Imported", "r t y")],
        [],
    )

    assert result is False
    assert bot.playlist == original
    assert calls == ["refresh"]
    assert len(warnings) == 1
    assert warnings[0][2] == "playlist.bulk_save_failed"
