"""Qt-facing controller for the local AstraKeys playlist screen."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6 import QtCore, QtWidgets

from astrakeys_core.playlist_library import filter_playlist_indices


class PlaylistController:
    """Own playlist-screen actions while delegating data mutations to PlaylistService.

    The main window remains the host for widgets and playback state. Dependencies
    such as translation and persistence callbacks are injected to keep this
    controller independent of the application composition module.
    """

    def __init__(
        self,
        host,
        *,
        translate: Callable[..., str],
        backup_playlist: Callable[[], object],
        save_draft: Callable[[str], object],
        playlist_file: str,
    ):
        self.host = host
        self.translate = translate
        self.backup_playlist = backup_playlist
        self.save_draft = save_draft
        self.playlist_file = playlist_file


    def add_song(self):
        host = self.host
        text = host.song_input.toPlainText().strip()
        if not text:
            return

        default = self.translate('songs.default_name', n=len(host.bot.playlist) + 1)
        name, ok = QtWidgets.QInputDialog.getText(
            host,
            self.translate('songs.name_title'),
            self.translate('songs.name_label'),
            text=default,
        )
        if not ok or not name.strip():
            name = default

        result = host.playlist_service.add_song(host.bot.playlist, name, text)
        if result.reason == "empty":
            QtWidgets.QMessageBox.warning(
                host, self.translate('ui.error'), self.translate('recording.empty')
            )
            return

        host.bot.playlist = list(result.songs)
        if result.was_empty:
            host.bot.song_index = 0
            host.bot.song_name = result.name
            host.bot.song = result.content
            host.bot.note_index = 0
            host.bot.frozen_note_index = 0
            host.bot.playback_start_index = 0
            host.bot.progress = 0
            host.bot._reset_ctrl_state()
            host.bot._apply_song_profile()

        host.local_search_input.clear()
        host._local_playlist_search_timer.stop()
        host.refresh_list()
        host.song_list.setCurrentRow(result.index)
        host._save_playlist_silent()
        host.song_input.clear()
        self.save_draft("")


    def remove_song(self):
        host = self.host
        row = host.song_list.currentRow()
        if not 0 <= row < len(host.bot.playlist):
            return

        reply = QtWidgets.QMessageBox.question(
            host,
            self.translate('songs.delete_title'),
            self.translate('songs.delete_text', name=host.bot.playlist[row][0]),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply != QtWidgets.QMessageBox.StandardButton.Yes:
            return

        result = host.playlist_service.remove_song(
            host.bot.playlist,
            row,
            host.bot.song_index,
        )
        if result is None:
            return

        host.bot.playlist = list(result.songs)
        host.bot.song_index = result.selected_index
        removing_current = result.removed_current

        if not host.bot.playlist:
            host.bot.playing = False
            if host.bot.is_playback:
                host.bot.stop_playback()
            host.bot.release_all()
            host.bot.song_index = 0
            host.bot.song_name = ""
            host.bot.song = ""
            host.bot.note_index = 0
            host.bot.playback_start_index = 0
            host.song_display.clear()
        elif removing_current:
            host.bot.playing = False
            if host.bot.is_playback:
                host.bot.stop_playback()
            host.bot.release_all()
            host.bot.song_name, host.bot.song = host.bot.playlist[host.bot.song_index]
            host.bot.note_index = 0
            host.bot.frozen_note_index = 0
            host.bot.playback_start_index = 0
            host.bot.progress = 0
            host.bot._reset_ctrl_state()
            host.bot._apply_song_profile()

        host.refresh_list()
        host._save_playlist_silent()


    def rename_song(self):
        host = self.host
        row = host.song_list.currentRow()
        if not 0 <= row < len(host.bot.playlist):
            return

        current_name, _content = host.bot.playlist[row]
        new_name, ok = QtWidgets.QInputDialog.getText(
            host,
            self.translate('recordings.rename'),
            self.translate('songs.new_name'),
            text=str(current_name or "Song"),
        )
        if not ok or not new_name.strip():
            return

        result = host.playlist_service.rename_song(
            host.bot.playlist,
            row,
            new_name,
        )
        if result is None:
            return

        host.bot.playlist = list(result.songs)
        if row == host.bot.song_index:
            host.bot.song_name = result.name
        item = host.song_list.item(row)
        if item:
            item.setText(result.name)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, result.content)
        if row < len(host._local_playlist_search_names):
            host._local_playlist_search_names[row] = result.name.casefold()
        host._apply_local_playlist_filter()
        host._save_playlist_silent()


    def _save_playlist_silent(self):
        host = self.host
        self.backup_playlist()
        return host.playlist_store.save(host.bot.playlist)


    def save_playlist(self):
        host = self.host
        try:
            host._save_playlist_silent()
            QtWidgets.QMessageBox.information(host, self.translate('ui.done'), self.playlist_file)
        except Exception as e:  # noqa: BLE001 - show unexpected UI persistence errors to the user
            QtWidgets.QMessageBox.critical(host, self.translate('ui.error'), str(e))


    def _on_song_selected(self, row):
        host = self.host
        if row < 0 or row >= len(host.bot.playlist):
            return
        if row == host.bot.song_index:
            return
        host.bot._log_play_end()
        if host.bot.is_playback:
            host.bot.stop_playback()
        host.bot.playing = False
        host.bot.song_index = row
        host.bot.song_name, host.bot.song = host.bot.playlist[row]
        host.bot.note_index = 0
        host.bot.frozen_note_index = 0
        host.bot.progress = 0
        host.bot.playback_start_index = 0
        host.bot._reset_ctrl_state()
        host.bot._apply_song_profile()
        if host.bot.current_transpose != host.bot.initial_transpose:
            host.bot._handle_transpose(host.bot.initial_transpose)
        host._apply_profile_to_ui()


    def handle_rows_moved(self, *args):
        host = self.host
        QtCore.QTimer.singleShot(0, host._rebuild_playlist_from_list)


    def _rebuild_playlist_from_list(self):
        host = self.host
        was_updates_enabled = host.song_list.updatesEnabled()
        was_signals_blocked = host.song_list.blockSignals(True)
        host.song_list.setUpdatesEnabled(False)
        old_index = host.bot.song_index
        current_song = (host.bot.song_name, host.bot.song)
        try:
            new_playlist = []
            for row in range(host.song_list.count()):
                item = host.song_list.item(row)
                content = item.data(QtCore.Qt.ItemDataRole.UserRole) or ""
                new_playlist.append((item.text(), content))

            result = host.playlist_service.reorder_playlist(
                new_playlist,
                current_song,
                old_index,
            )
            host.bot.playlist = list(result.songs)
            host.bot.song_index = result.selected_index
            if result.songs:
                host.bot.song_name, host.bot.song = result.songs[result.selected_index]
            else:
                host.bot.song_index = 0
                host.bot.song_name = ""
                host.bot.song = ""

            host._local_playlist_search_names = [
                name.casefold() for name, _content in new_playlist
            ]
            if new_playlist:
                host.song_list.setCurrentRow(result.selected_index)
        finally:
            host.song_list.blockSignals(was_signals_blocked)
            host.song_list.setUpdatesEnabled(was_updates_enabled)
            if was_updates_enabled:
                host.song_list.update()

        host._save_playlist_silent()
        host._apply_local_playlist_filter()


    def _apply_local_playlist_filter(self):
        host = self.host
        if not hasattr(host, "song_list") or not hasattr(host, "local_search_input"):
            return

        visible_rows = filter_playlist_indices(
            host._local_playlist_search_names,
            host.local_search_input.text(),
        )
        was_updates_enabled = host.song_list.updatesEnabled()
        was_signals_blocked = host.song_list.blockSignals(True)
        current_item = host.song_list.currentItem()
        host.song_list.setUpdatesEnabled(False)
        try:
            for row in range(host.song_list.count()):
                item = host.song_list.item(row)
                if item is not None:
                    should_hide = row not in visible_rows
                    if item.isHidden() != should_hide:
                        item.setHidden(should_hide)

            query_active = bool(host.local_search_input.text().strip())
            host.song_list.setDragDropMode(
                QtWidgets.QAbstractItemView.DragDropMode.NoDragDrop
                if query_active
                else QtWidgets.QAbstractItemView.DragDropMode.InternalMove
            )

            if query_active:
                if current_item is not None and current_item.isHidden():
                    host.song_list.setCurrentRow(-1)
            elif 0 <= host.bot.song_index < host.song_list.count():
                host.song_list.setCurrentRow(host.bot.song_index)

            host.local_playlist_count.setText(
                self.translate(
                    "playlist.local_count",
                    shown=len(visible_rows),
                    total=len(host._local_playlist_search_names),
                )
            )
        finally:
            host.song_list.blockSignals(was_signals_blocked)
            host.song_list.setUpdatesEnabled(was_updates_enabled)
            if was_updates_enabled:
                host.song_list.update()


    def refresh_list(self):
        host = self.host
        was_updates_enabled = host.song_list.updatesEnabled()
        was_signals_blocked = host.song_list.blockSignals(True)
        host.song_list.setUpdatesEnabled(False)
        try:
            host.song_list.clear()
            names = [str(name) for name, _content in host.bot.playlist]
            host._local_playlist_search_names = [
                name.casefold() for name in names
            ]
            host.song_list.addItems(names)
            for row, (_name, content) in enumerate(host.bot.playlist):
                host.song_list.item(row).setData(
                    QtCore.Qt.ItemDataRole.UserRole, content
                )
            if 0 <= host.bot.song_index < len(host.bot.playlist):
                host.song_list.setCurrentRow(host.bot.song_index)
        finally:
            host.song_list.blockSignals(was_signals_blocked)
            host.song_list.setUpdatesEnabled(was_updates_enabled)
            if was_updates_enabled:
                host.song_list.update()
        host._apply_local_playlist_filter()

