"""Qt-facing controller for the community catalogue and VP Sheets import."""

from __future__ import annotations

import logging
import os

from PyQt6 import QtCore, QtGui, QtWidgets

from astrakeys_core.playlist_library import load_bundled_playlist
from astrakeys_core.shared_catalog import build_catalog_submission_url
from astrakeys_core.vp_sheets import (
    normalize_vp_sheet_notes,
    normalize_vp_sheet_title,
)

logger = logging.getLogger("AstraKeys.shared_catalog_controller")


class SharedCatalogController(QtCore.QObject):
    """Manage bundled/online songs and import/export actions for the playlist UI.

    The main window remains the owner of the actual widgets, playlist, and
    playback state. Dependencies that vary by build are injected so the
    controller can run without importing the application composition root.
    """

    def __init__(
        self,
        host,
        *,
        translate,
        has_webengine: bool,
        vp_sheets_url: str,
        app_data_dir: str,
        bundled_playlist_file: str,
        browser_dialog_factory,
        catalog_worker_factory,
    ):
        if not callable(translate):
            raise TypeError("translate must be callable")
        if not callable(browser_dialog_factory):
            raise TypeError("browser_dialog_factory must be callable")
        if not callable(catalog_worker_factory):
            raise TypeError("catalog_worker_factory must be callable")
        super().__init__(host if isinstance(host, QtCore.QObject) else None)
        self.host = host
        self._tr = translate
        self._has_webengine = bool(has_webengine)
        self._vp_sheets_url = str(vp_sheets_url)
        self._app_data_dir = str(app_data_dir)
        self._bundled_playlist_file = str(bundled_playlist_file)
        self._browser_dialog_factory = browser_dialog_factory
        self._catalog_worker_factory = catalog_worker_factory

    def _load_bundled_catalog(self):
        host = self.host
        host.bundled_shared_catalog = []
        if os.path.isfile(self._bundled_playlist_file):
            try:
                bundled_songs, _catalogue_digest = load_bundled_playlist(
                    self._bundled_playlist_file
                )
                host.bundled_shared_catalog = [
                    (str(name).strip() or "Song", host.bot.sanitize_song(content))
                    for name, content in bundled_songs
                    if isinstance(content, str) and content.strip()
                ]
                logger.info(
                    "Loaded %s release-bundled songs.",
                    len(host.bundled_shared_catalog),
                )
            except Exception as exc:  # noqa: BLE001 - malformed optional bundled data is non-fatal
                logger.error("Could not load the bundled catalogue: %s", exc)
        self._combine_shared_catalogs()
        return len(host.bundled_shared_catalog)

    def _combine_shared_catalogs(self):
        host = self.host
        combined = []
        seen = set()
        for name, content in (
            host.bundled_shared_catalog + host.online_shared_catalog
        ):
            clean_content = host.bot.sanitize_song(content).strip()
            fingerprint = clean_content.casefold()
            if not clean_content or fingerprint in seen:
                continue
            seen.add(fingerprint)
            combined.append((str(name).strip() or "Song", clean_content))
        host.shared_catalog = combined
        self.refresh_shared_catalog()

    @QtCore.pyqtSlot(int)
    def _on_playlist_tab_changed(self, index):
        if index == 1 and not self.host._online_catalog_loaded:
            self.refresh_online_shared_catalog()

    def refresh_online_shared_catalog(self):
        host = self.host
        if (
            host._shared_catalog_thread is not None
            and host._shared_catalog_thread.isRunning()
        ):
            return

        host.refresh_shared_btn.setEnabled(False)
        host.shared_catalog_info.setText(self._tr("playlist.online_loading"))
        thread = QtCore.QThread(host)
        worker = self._catalog_worker_factory()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.completed.connect(self._on_online_catalog_loaded)
        worker.completed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_catalog_thread_finished)
        host._shared_catalog_thread = thread
        host._shared_catalog_worker = worker
        thread.start()

    @QtCore.pyqtSlot()
    def _on_catalog_thread_finished(self):
        """Release worker/thread wrappers after the background job exits."""
        host = self.host
        host._shared_catalog_thread = None
        host._shared_catalog_worker = None

    @QtCore.pyqtSlot(object, object)
    def _on_online_catalog_loaded(self, songs, error):
        host = self.host
        if str(error) == "__cancelled__":
            host._online_catalog_loaded = False
            host.refresh_shared_btn.setEnabled(True)
            return
        if not error:
            host.online_shared_catalog = [
                (str(name).strip() or "Song", host.bot.sanitize_song(content))
                for name, content in songs
                if isinstance(content, str) and content.strip()
            ]
        host._online_catalog_loaded = not bool(error)
        self._combine_shared_catalogs()
        host.refresh_shared_btn.setEnabled(True)
        if error:
            logger.warning(
                "Could not refresh the community catalogue: %s", error
            )
            host.shared_catalog_info.setText(
                self._tr("playlist.online_failed", error=str(error)[:180])
            )
        # refresh_shared_catalog() already displays the loaded count or an
        # explicit empty-catalogue message after _combine_shared_catalogs().

    def refresh_shared_catalog(self):
        host = self.host
        if not hasattr(host, "shared_song_list"):
            return

        search_text = host.shared_search_input.text().strip().casefold()
        host.shared_song_list.blockSignals(True)
        try:
            host.shared_song_list.clear()
            visible = 0

            for name, content in host.shared_catalog:
                if search_text and (
                    search_text not in name.casefold()
                    and search_text not in content.casefold()
                ):
                    continue
                item = QtWidgets.QListWidgetItem(name)
                item.setData(QtCore.Qt.ItemDataRole.UserRole, content)
                host.shared_song_list.addItem(item)
                visible += 1

            if host._online_catalog_loaded and not host.shared_catalog:
                host.shared_catalog_info.setText(self._tr("playlist.online_empty"))
            else:
                host.shared_catalog_info.setText(
                    self._tr(
                        "playlist.shared_count",
                        total=len(host.shared_catalog),
                        shown=visible,
                    )
                )
        finally:
            host.shared_song_list.blockSignals(False)

    def open_shared_catalog(self):
        host = self.host
        if not self._has_webengine:
            QtWidgets.QMessageBox.information(
                host,
                self._tr("playlist.shared_tab"),
                self._tr("vp_browser.lite_notice"),
            )
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(self._vp_sheets_url))
            return
        dialog = self._browser_dialog_factory(
            search_query=host.shared_search_input.text(),
            search_field=host.shared_search_type.currentData() or "title",
            parent=host,
            translate=self._tr,
            app_data_dir=self._app_data_dir,
        )
        dialog.song_added.connect(self._add_song_to_local)
        dialog.exec()

    @QtCore.pyqtSlot(str, str)
    def _add_song_to_local(self, raw_name, raw_content):
        host = self.host
        try:
            original_name = str(raw_name or "")
            clean_name = normalize_vp_sheet_title(original_name)
            raw_content = normalize_vp_sheet_notes(
                str(raw_content or ""), title=original_name
            )
            raw_name = clean_name or raw_name
        except (TypeError, ValueError, UnicodeError) as exc:
            logger.warning("VP Sheets import normalization skipped: %s", exc)

        result = host.playlist_service.add_song(
            host.bot.playlist,
            str(raw_name or ""),
            str(raw_content or ""),
            reject_duplicate_content=True,
        )
        if result.reason == "empty":
            QtWidgets.QMessageBox.warning(
                host, self._tr("ui.error"), self._tr("recording.empty")
            )
            return False
        if result.reason == "duplicate":
            QtWidgets.QMessageBox.information(
                host,
                self._tr("ui.info"),
                self._tr("playlist.already_local"),
            )
            return False

        if not host.playlist_controller._commit_playlist(result.songs):
            QtWidgets.QMessageBox.warning(
                host, self._tr("ui.error"), self._tr("playlist.save_failed")
            )
            return False

        name = result.name
        sanitized = result.content
        was_empty = result.was_empty
        if was_empty:
            host.bot.song_index = 0
            host.bot.song_name = name
            host.bot.song = sanitized
            host.bot.note_index = 0
            host.bot.frozen_note_index = 0
            host.bot.playback_start_index = 0
            host.bot.progress = 0
            host.bot._reset_ctrl_state()
            host.bot._apply_song_profile()

        host.local_search_input.clear()
        host._local_playlist_search_timer.stop()
        host.refresh_list()
        host.playlist_tabs.setCurrentIndex(0)
        # Importing a sheet should select it immediately so Play always targets
        # the song the user has just added, not the previously selected track.
        host.song_list.setCurrentRow(len(host.bot.playlist) - 1)
        host.refresh()
        host.status_label.setText(
            self._tr("playlist.added_to_local", name=name)
        )
        return True

    def publish_selected_song(self):
        host = self.host
        row = host.song_list.currentRow()
        if row < 0 or row >= len(host.bot.playlist):
            QtWidgets.QMessageBox.information(
                host, self._tr("ui.info"), self._tr("songs.select_first")
            )
            return

        name, content = host.bot.playlist[row]
        try:
            url = build_catalog_submission_url(name, content)
        except ValueError:
            QtWidgets.QMessageBox.warning(
                host, self._tr("ui.error"), self._tr("playlist.publish_too_large")
            )
            return

        answer = QtWidgets.QMessageBox.question(
            host,
            self._tr("playlist.publish_tooltip"),
            self._tr("playlist.publish_confirm", name=name),
            QtWidgets.QMessageBox.StandardButton.Yes
            | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return

        opened = QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
        if opened:
            host.status_label.setText(self._tr("playlist.publish_started"))
            QtWidgets.QMessageBox.information(
                host, self._tr("ui.done"), self._tr("playlist.publish_started")
            )
        else:
            QtWidgets.QApplication.clipboard().setText(url)
            QtWidgets.QMessageBox.information(
                host,
                self._tr("ui.info"),
                self._tr("playlist.publish_started") + "\nURL copied to clipboard.",
            )

    def add_shared_selected_to_local(self):
        host = self.host
        item = host.shared_song_list.currentItem()
        if item is None:
            QtWidgets.QMessageBox.information(
                host, self._tr("ui.info"), self._tr("playlist.select_shared_song")
            )
            return

        self._add_song_to_local(
            item.text(),
            item.data(QtCore.Qt.ItemDataRole.UserRole) or "",
        )

    def import_shared_song_from_clipboard(self):
        host = self.host
        content = QtWidgets.QApplication.clipboard().text().strip()
        if not content:
            QtWidgets.QMessageBox.information(
                host, self._tr("ui.info"), self._tr("playlist.clipboard_empty")
            )
            return

        name = normalize_vp_sheet_title(
            host.shared_song_name_input.text().strip()
        )
        if not name:
            name, ok = QtWidgets.QInputDialog.getText(
                host,
                self._tr("songs.name_title"),
                self._tr("songs.name_label"),
                text=f"VP Sheets {len(host.bot.playlist) + 1}",
            )
            if not ok:
                return

        try:
            name = normalize_vp_sheet_title(name) or name
            content = normalize_vp_sheet_notes(content, title=name)
        except (TypeError, ValueError, UnicodeError) as exc:
            logger.warning("VP Sheets clipboard normalization skipped: %s", exc)

        if self._add_song_to_local(name, content):
            host.shared_song_name_input.clear()
