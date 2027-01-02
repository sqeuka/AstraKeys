"""Qt-facing controller for the local AstraKeys playlist screen."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PyQt6 import QtCore, QtWidgets

from astrakeys_core.playlist_library import (
    allocate_unique_song_name,
    filter_playlist_indices,
)

logger = logging.getLogger("AstraKeys.playlist")


class PlaylistController(QtCore.QObject):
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
        bulk_worker_factory: Callable | None = None,
    ):
        super().__init__(host if isinstance(host, QtCore.QObject) else None)
        self.host = host
        self.translate = translate
        self.backup_playlist = backup_playlist
        self.save_draft = save_draft
        self.playlist_file = playlist_file
        self._bulk_worker_factory = bulk_worker_factory
        self._bulk_import_thread = None
        self._bulk_import_worker = None
        self._bulk_import_dialog = None

    def import_songs_bulk(self):
        """Import multiple playlist sources on a worker thread."""
        host = self.host
        if (
            self._bulk_import_thread is not None
            and self._bulk_import_thread.isRunning()
        ):
            return

        if self._bulk_worker_factory is None:
            raise RuntimeError("Bulk import worker is not configured")

        paths, _selected = QtWidgets.QFileDialog.getOpenFileNames(
            host,
            self.translate("playlist.bulk_dialog_title"),
            "",
            self.translate("playlist.bulk_file_filter"),
        )
        if not paths:
            return

        dialog = QtWidgets.QProgressDialog(
            self.translate("playlist.bulk_progress_prepare"),
            "",
            0,
            0,
            host,
        )
        dialog.setWindowTitle(self.translate("playlist.bulk_dialog_title"))
        dialog.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        dialog.setCancelButton(None)
        dialog.setMinimumDuration(0)
        dialog.show()
        self._bulk_import_dialog = dialog

        thread = QtCore.QThread(host)
        worker = self._bulk_worker_factory(paths)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._update_bulk_import_progress)
        worker.completed.connect(self._finish_bulk_import)
        worker.completed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._bulk_import_thread_finished)
        self._bulk_import_worker = worker
        self._bulk_import_thread = thread
        thread.start()

    @QtCore.pyqtSlot(int, int, str)
    def _update_bulk_import_progress(self, current, total, name):
        dialog = self._bulk_import_dialog
        if dialog is None:
            return
        total_value = max(1, int(total))
        current_value = max(0, min(int(current), total_value))
        dialog.setRange(0, total_value)
        dialog.setValue(current_value)
        dialog.setLabelText(
            self.translate(
                "playlist.bulk_progress",
                current=current_value,
                total=total_value,
                name=str(name),
            )
        )

    @QtCore.pyqtSlot()
    def _bulk_import_thread_finished(self):
        self._bulk_import_thread = None
        self._bulk_import_worker = None

    @QtCore.pyqtSlot(object, object)
    def _finish_bulk_import(self, songs, errors):
        host = self.host
        dialog = self._bulk_import_dialog
        if dialog is not None:
            dialog.close()
            self._bulk_import_dialog = None

        original_playlist = list(host.bot.playlist)
        valid_playlist = [
            (str(name or "Song"), content)
            for name, content in original_playlist
            if isinstance(content, str) and content.strip()
        ]
        existing_contents = {
            " ".join(content.split()).casefold()
            for _name, content in valid_playlist
        }
        existing_names = {
            str(name).casefold() for name, _content in valid_playlist
        }
        next_name_suffixes = {}
        additions = []
        skipped = 0

        for record in songs or ():
            if not isinstance(record, (tuple, list)) or len(record) != 2:
                skipped += 1
                continue
            raw_name, raw_content = record
            try:
                sanitized = host.bot.sanitize_song(raw_content)
            except (TypeError, ValueError, UnicodeError):
                skipped += 1
                continue
            content = str(sanitized or "").strip()
            fingerprint = " ".join(content.split()).casefold()
            if not fingerprint or fingerprint in existing_contents:
                skipped += 1
                continue

            base_name = str(raw_name or "").strip() or (
                f"Song {len(valid_playlist) + len(additions) + 1}"
            )
            name = allocate_unique_song_name(
                base_name,
                existing_names,
                next_name_suffixes,
            )
            additions.append((name, sanitized))
            existing_contents.add(fingerprint)

        errors = list(errors or [])
        if additions:
            candidate_playlist = valid_playlist + additions
            if not self._commit_playlist(candidate_playlist):
                QtWidgets.QMessageBox.warning(
                    host,
                    self.translate("ui.error"),
                    self.translate("playlist.bulk_save_failed"),
                )
                return False

            if not valid_playlist:
                host.bot.song_index = 0
                host.bot.song_name, host.bot.song = candidate_playlist[0]
                host.bot.note_index = 0
                host.bot.frozen_note_index = 0
                host.bot.playback_start_index = 0
                host.bot.progress = 0
                host.bot._reset_ctrl_state()
                host.bot._apply_song_profile()

            host.refresh_list()
            if not valid_playlist:
                host.song_list.setCurrentRow(0)
            if hasattr(host, "trainer_panel"):
                host.trainer_panel.refresh_songs()

        summary = self.translate(
            "playlist.bulk_summary",
            added=len(additions),
            skipped=skipped,
            errors=len(errors),
        )
        if errors:
            details = "\n".join(str(error) for error in errors[:8])
            summary += self.translate(
                "playlist.bulk_first_errors",
                details=details,
            )
            if len(errors) > 8:
                summary += self.translate(
                    "playlist.bulk_more_errors",
                    count=len(errors) - 8,
                )

        QtWidgets.QMessageBox.information(
            host,
            self.translate("playlist.bulk_done_title"),
            summary,
        )
        if additions:
            host.status_label.setText(
                self.translate("playlist.bulk_added", count=len(additions))
            )
        return True

    def add_song(self):
        host = self.host
        text = host.song_input.toPlainText().strip()
        if not text:
            return

        default = self.translate("songs.default_name", n=len(host.bot.playlist) + 1)
        name, ok = QtWidgets.QInputDialog.getText(
            host,
            self.translate("songs.name_title"),
            self.translate("songs.name_label"),
            text=default,
        )
        if not ok:
            return
        name = name.strip() or default

        result = host.playlist_service.add_song(host.bot.playlist, name, text)
        if result.reason == "empty":
            QtWidgets.QMessageBox.warning(
                host, self.translate("ui.error"), self.translate("recording.empty")
            )
            return

        if not self._commit_playlist(result.songs):
            QtWidgets.QMessageBox.warning(
                host,
                self.translate("ui.error"),
                self.translate("playlist.save_failed"),
            )
            return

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
        host.song_input.clear()
        self.save_draft("")

    def remove_song(self):
        host = self.host
        row = host.song_list.currentRow()
        if not 0 <= row < len(host.bot.playlist):
            return

        reply = QtWidgets.QMessageBox.question(
            host,
            self.translate("songs.delete_title"),
            self.translate("songs.delete_text", name=host.bot.playlist[row][0]),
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
        if not self._commit_playlist(result.songs):
            QtWidgets.QMessageBox.warning(
                host,
                self.translate("ui.error"),
                self.translate("playlist.save_failed"),
            )
            return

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
            notify_song_changed = getattr(host.bot, "_notify_song_changed", None)
            if callable(notify_song_changed):
                notify_song_changed()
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
            notify_song_changed = getattr(host.bot, "_notify_song_changed", None)
            if callable(notify_song_changed):
                notify_song_changed()
            host.bot._reset_ctrl_state()
            host.bot._apply_song_profile()

        host.refresh_list()
        if hasattr(host, "trainer_panel"):
            host.trainer_panel.refresh_songs()

    def rename_song(self):
        host = self.host
        row = host.song_list.currentRow()
        if not 0 <= row < len(host.bot.playlist):
            return

        current_name, _content = host.bot.playlist[row]
        new_name, ok = QtWidgets.QInputDialog.getText(
            host,
            self.translate("recordings.rename"),
            self.translate("songs.new_name"),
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
        if not self._commit_playlist(result.songs):
            QtWidgets.QMessageBox.warning(
                host,
                self.translate("ui.error"),
                self.translate("playlist.save_failed"),
            )
            return

        if row == host.bot.song_index:
            host.bot.song_name = result.name
        item = host.song_list.item(row)
        if item:
            item.setText(result.name)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, result.content)
        if row < len(host._local_playlist_search_names):
            host._local_playlist_search_names[row] = result.name.casefold()
        host._apply_local_playlist_filter()
        if hasattr(host, "trainer_panel"):
            host.trainer_panel.refresh_songs()

    def _commit_playlist(self, candidate, *, refresh_on_failure=True):
        """Persist a candidate playlist atomically or restore the previous model."""
        host = self.host
        previous = list(host.bot.playlist)
        host.bot.playlist = list(candidate)
        try:
            saved = bool(host._save_playlist_silent())
        except Exception:  # noqa: BLE001 - persistence adapters may raise unexpected errors
            logger.exception("Could not persist candidate playlist; restoring previous model")
            saved = False
        if saved:
            return True

        host.bot.playlist = previous
        if refresh_on_failure:
            host.refresh_list()
        return False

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
        was_active = bool(host.bot.playing or host.bot.is_playback)
        select_song = getattr(host.bot, "select_song", None)
        if callable(select_song):
            # Switching the selected row while playing continues from the new
            # track's beginning; idle selection remains idle.
            if not select_song(row, continue_playback=was_active):
                # If the previous Timed Notes worker is still stopping, keep
                # the visible selection consistent with the song still owned
                # by the transport.
                if hasattr(host, "song_list"):
                    signals_were_blocked = host.song_list.blockSignals(True)
                    try:
                        host.song_list.setCurrentRow(host.bot.song_index)
                    finally:
                        host.song_list.blockSignals(signals_were_blocked)
                return
        else:
            # Compatibility for minimal test doubles and legacy integrations.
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
            notify_song_changed = getattr(host.bot, "_notify_song_changed", None)
            if callable(notify_song_changed):
                notify_song_changed()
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
        committed = False
        try:
            reordered = []
            for row in range(host.song_list.count()):
                item = host.song_list.item(row)
                content = item.data(QtCore.Qt.ItemDataRole.UserRole) or ""
                reordered.append((item.text(), content))

            result = host.playlist_service.reorder_playlist(
                reordered,
                current_song,
                old_index,
            )
            committed = self._commit_playlist(
                result.songs,
                refresh_on_failure=False,
            )
            if committed:
                host.bot.song_index = result.selected_index
                if result.songs:
                    host.bot.song_name, host.bot.song = result.songs[result.selected_index]
                else:
                    host.bot.song_index = 0
                    host.bot.song_name = ""
                    host.bot.song = ""

                host._local_playlist_search_names = [
                    name.casefold() for name, _content in result.songs
                ]
                if result.songs:
                    host.song_list.setCurrentRow(result.selected_index)
        finally:
            host.song_list.blockSignals(was_signals_blocked)
            host.song_list.setUpdatesEnabled(was_updates_enabled)
            if was_updates_enabled:
                host.song_list.update()

        if not committed:
            host.refresh_list()
            return False
        host._apply_local_playlist_filter()
        return True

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

