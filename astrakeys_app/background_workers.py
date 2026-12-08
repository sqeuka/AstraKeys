"""Qt-backed background tasks used by the desktop application."""

from __future__ import annotations

import os
import sys
import threading

import requests
from PyQt6 import QtCore

from astrakeys_core.playlist_library import load_playlist_sources
from astrakeys_core.shared_catalog import load_shared_catalog
from astrakeys_core.update_manager import fetch_release_catalog, parse_checksum_file
from astrakeys_platform.updater import (
    download_asset_to_file,
    sha256_file,
    wait_for_update_resume,
)


class BulkPlaylistImportWorker(QtCore.QObject):
    progress = QtCore.pyqtSignal(int, int, str)
    completed = QtCore.pyqtSignal(object, object)

    def __init__(self, sources):
        super().__init__()
        self.sources = list(sources)
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    @QtCore.pyqtSlot()
    def run(self):
        try:
            songs, errors = load_playlist_sources(
                self.sources,
                progress=self.progress.emit,
                cancel_event=self.cancel_event,
            )
            if self.cancel_event.is_set():
                self.completed.emit([], [])
            else:
                self.completed.emit(songs, errors)
        except Exception as exc:  # noqa: BLE001 - return an import error to the GUI thread
            self.completed.emit([], [str(exc)])


class SharedCatalogWorker(QtCore.QObject):
    completed = QtCore.pyqtSignal(object, object)

    def __init__(self):
        super().__init__()
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    @QtCore.pyqtSlot()
    def run(self):
        if self.cancel_event.is_set():
            self.completed.emit([], "__cancelled__")
            return
        try:
            songs = load_shared_catalog(cancel_event=self.cancel_event)
            error = "__cancelled__" if self.cancel_event.is_set() else ""
            self.completed.emit(songs if not error else [], error)
        except Exception as exc:  # noqa: BLE001 - report network errors to the GUI
            error = (
                "__cancelled__"
                if self.cancel_event.is_set() or str(exc) == "__cancelled__"
                else str(exc)
            )
            self.completed.emit([], error)


class ReleaseCatalogWorker(QtCore.QObject):
    completed = QtCore.pyqtSignal(object, str)

    def __init__(self):
        super().__init__()
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    @QtCore.pyqtSlot()
    def run(self):
        if self.cancel_event.is_set():
            self.completed.emit([], "__cancelled__")
            return
        try:
            releases = fetch_release_catalog(cancel_event=self.cancel_event)
            error = "__cancelled__" if self.cancel_event.is_set() else ""
            self.completed.emit(releases if not error else [], error)
        except Exception as exc:  # noqa: BLE001 - return network/API errors to the UI
            error = (
                "__cancelled__"
                if self.cancel_event.is_set() or str(exc) == "__cancelled__"
                else str(exc)
            )
            self.completed.emit([], error)


class UpdateDownloadWorker(QtCore.QObject):
    progress = QtCore.pyqtSignal(int)
    completed = QtCore.pyqtSignal(bool, str, str, str)

    def __init__(self, release, flavor, pause_event=None, cancel_event=None):
        super().__init__()
        self.release = release
        self.flavor = flavor
        self.pause_event = pause_event or threading.Event()
        if pause_event is None:
            self.pause_event.set()
        self.cancel_event = cancel_event or threading.Event()

    @QtCore.pyqtSlot()
    def run(self):
        temporary_path = ""
        try:
            variant = self.release["variants"][self.flavor]
            filename = variant["filename"]
            install_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
            temporary_path = os.path.join(
                install_dir,
                f".AstraKeys-{self.flavor}-{os.getpid()}-update.exe",
            )

            def report_progress(value):
                self.progress.emit(max(0, min(95, int(value * 0.95))))

            ok, error = download_asset_to_file(
                variant["url"],
                temporary_path,
                progress_callback=report_progress,
                pause_event=self.pause_event,
                cancel_event=self.cancel_event,
                expected_size=variant.get("size"),
            )
            if not ok:
                raise RuntimeError(error or "Could not download the update.")
            if not wait_for_update_resume(self.pause_event, self.cancel_event):
                raise RuntimeError("__cancelled__")

            self.progress.emit(96)
            if not wait_for_update_resume(self.pause_event, self.cancel_event):
                raise RuntimeError("__cancelled__")
            with requests.get(
                variant["checksum_url"],
                timeout=(5, 15),
                headers={"User-Agent": "AstraKeys-updater"},
            ) as checksum_response:
                checksum_response.raise_for_status()
                checksum_text = checksum_response.text
            if not wait_for_update_resume(self.pause_event, self.cancel_event):
                raise RuntimeError("__cancelled__")
            expected_digest = parse_checksum_file(
                checksum_text,
                filename,
            )
            actual_digest = sha256_file(
                temporary_path,
                pause_event=self.pause_event,
                cancel_event=self.cancel_event,
            )
            if actual_digest != expected_digest:
                raise RuntimeError(
                    "The downloaded update failed SHA-256 verification."
                )

            published_digest = variant.get("digest", "")
            if published_digest.startswith("sha256:"):
                published_digest = published_digest.split(":", 1)[1]
                if actual_digest != published_digest:
                    raise RuntimeError(
                        "The GitHub asset digest does not match the downloaded file."
                    )

            if self.cancel_event.is_set():
                raise RuntimeError("__cancelled__")
            self.progress.emit(100)
            self.completed.emit(True, temporary_path, filename, "")
        except Exception as exc:  # noqa: BLE001 - report the failure to the UI
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    pass
            error = (
                "__cancelled__"
                if self.cancel_event.is_set() or str(exc) == "__cancelled__"
                else str(exc)
            )
            self.completed.emit(False, "", "", error)
