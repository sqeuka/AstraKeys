"""Qt-side coordinator for checking and installing AstraKeys updates."""

from __future__ import annotations

import logging
import os
import threading

from PyQt6 import QtCore, QtWidgets

logger = logging.getLogger("AstraKeys.update_controller")


class UpdateControllerMixin:
    """Own update flow state and coordinate injected platform/UI components.

    The host widget provides show_message_box(). Worker, dialog and version
    dependencies are injected so the update flow can be tested independently
    from the monolithic application module.
    """

    def _configure_update_controller(
        self,
        *,
        translate,
        update_supported,
        build_flavor,
        current_version,
        select_release,
        version_parser,
        selection_dialog_factory,
        progress_dialog_factory,
        release_worker_factory,
        download_worker_factory,
        replace_and_restart,
    ):
        callbacks = {
            "translate": translate,
            "select_release": select_release,
            "version_parser": version_parser,
            "selection_dialog_factory": selection_dialog_factory,
            "progress_dialog_factory": progress_dialog_factory,
            "release_worker_factory": release_worker_factory,
            "download_worker_factory": download_worker_factory,
            "replace_and_restart": replace_and_restart,
        }
        for name, callback in callbacks.items():
            if not callable(callback):
                raise TypeError(f"{name} must be callable")

        self._update_translate = translate
        self._update_supported = bool(update_supported)
        self._build_flavor = build_flavor
        self._current_version = current_version
        self._select_release = select_release
        self._version_parser = version_parser
        self._selection_dialog_factory = selection_dialog_factory
        self._progress_dialog_factory = progress_dialog_factory
        self._release_worker_factory = release_worker_factory
        self._download_worker_factory = download_worker_factory
        self._replace_and_restart = replace_and_restart

        self._update_in_progress = False
        self._update_automatic = False
        self._release_lookup_thread = None
        self._release_lookup_worker = None
        self._update_download_thread = None
        self._update_download_worker = None
        self.update_progress = None
        self._update_dialog = None
        self._update_pause_event = None
        self._update_cancel_event = None

    def gui_update_client(self, automatic=False):
        if getattr(self, "_update_in_progress", False):
            return
        if not self._update_supported:
            if not automatic:
                self.show_message_box(
                    self._update_translate("update.error"),
                    self._update_translate("update.windows_only"),
                )
            return

        self._update_in_progress = True
        self._update_automatic = bool(automatic)

        thread = QtCore.QThread(self)
        worker = self._release_worker_factory()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.completed.connect(self._on_update_catalog_loaded)
        worker.completed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(
            lambda: setattr(self, "_release_lookup_thread", None)
        )
        self._release_lookup_thread = thread
        self._release_lookup_worker = worker
        thread.start()

    def _on_update_catalog_loaded(self, releases, error):
        if str(error) == "__cancelled__":
            self._finish_update()
            return
        if error:
            logger.warning("Could not check AstraKeys updates: %s", error)
            self._finish_update(
                self._update_translate("update.error") + ": " + str(error),
                show_message=not self._update_automatic,
            )
            return
        if not releases:
            self._finish_update(
                self._update_translate("update.no_compatible"),
                show_message=not self._update_automatic,
            )
            return

        current_flavor = self._build_flavor
        if self._update_automatic:
            release = self._select_release(releases, current_flavor)
            flavor = current_flavor
            if not release or release["version_tuple"] <= self._version_parser(self._current_version):
                self._finish_update()
                return
        else:
            dialog = self._selection_dialog_factory(releases, current_flavor, self)
            if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                self._finish_update()
                return
            release, flavor = dialog.selected_update()
            if not release or not flavor:
                self._finish_update(
                    self._update_translate("update.no_compatible"),
                    show_message=True,
                )
                return

            selected_version = release["version_tuple"]
            current_version = self._version_parser(self._current_version)
            if selected_version < current_version:
                answer = QtWidgets.QMessageBox.question(
                    self,
                    self._update_translate("update.choose_title"),
                    self._update_translate(
                        "update.downgrade",
                        selected=f"v{release['version']}",
                        current=f"v{self._current_version}",
                    ),
                    QtWidgets.QMessageBox.StandardButton.Yes
                    | QtWidgets.QMessageBox.StandardButton.No,
                    QtWidgets.QMessageBox.StandardButton.No,
                )
                if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                    self._finish_update()
                    return
            elif (
                selected_version == current_version
                and flavor == current_flavor
            ):
                self._finish_update(
                    self._update_translate("update.latest"),
                    show_message=True,
                )
                return

        self._start_update_download(release, flavor)

    def _start_update_download(self, release, flavor):
        self._update_pause_event = threading.Event()
        self._update_pause_event.set()
        self._update_cancel_event = threading.Event()
        edition = self._update_translate("update.full") if flavor == "full" else self._update_translate("update.lite")
        self._update_dialog = self._progress_dialog_factory(
            release.get("version", self._current_version), edition, self
        )
        self.update_progress = self._update_dialog.progress_bar
        self._update_dialog.pause_requested.connect(self.toggle_update_pause)
        self._update_dialog.cancel_requested.connect(self.cancel_update_download)
        self._update_dialog.show()

        thread = QtCore.QThread(self)
        worker = self._download_worker_factory(
            release,
            flavor,
            pause_event=self._update_pause_event,
            cancel_event=self._update_cancel_event,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._update_dialog.set_progress)
        worker.completed.connect(self._on_update_download_completed)
        worker.completed.connect(thread.quit)
        worker.completed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(
            lambda: setattr(self, "_update_download_thread", None)
        )
        self._update_download_thread = thread
        self._update_download_worker = worker
        thread.start()

    def toggle_update_pause(self):
        pause_event = self._update_pause_event
        if pause_event is None or self._update_cancel_event is None:
            return
        if pause_event.is_set():
            pause_event.clear()
            paused = True
        else:
            pause_event.set()
            paused = False
        if self._update_dialog is not None:
            self._update_dialog.set_paused(paused)

    def cancel_update_download(self):
        cancel_event = self._update_cancel_event
        if cancel_event is not None:
            cancel_event.set()
        if self._update_dialog is not None:
            self._update_dialog.set_cancelling()

    def _on_update_download_completed(
        self,
        success,
        temporary_path,
        target_name,
        error,
    ):
        cancel_event = self._update_cancel_event
        cancelled = (
            cancel_event is not None and cancel_event.is_set()
        ) or str(error) == "__cancelled__"
        self._update_in_progress = False
        self._close_update_progress_dialog()
        if cancelled:
            # Cancellation wins even if the worker emitted success just before
            # the UI processed the user's final cancel request.
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    logger.warning(
                        "Could not remove cancelled update download: %s",
                        temporary_path,
                    )
            logger.info("AstraKeys update was cancelled by the user.")
            self._finish_update()
            return
        if not success:
            logger.error("AstraKeys update failed: %s", error)
            self.show_message_box(self._update_translate("update.error"), str(error))
            return
        try:
            self._replace_and_restart(
                temporary_path,
                target_name,
                self._update_supported,
            )
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            logger.exception("Could not restart after AstraKeys update")
            try:
                if os.path.exists(temporary_path):
                    os.remove(temporary_path)
            except OSError:
                pass
            self.show_message_box(self._update_translate("update.error"), str(exc))

    def _close_update_progress_dialog(self):
        dialog = self._update_dialog
        self._update_dialog = None
        self.update_progress = None
        if dialog is not None:
            dialog.allow_close()

    def _finish_update(self, message="", show_message=False):
        self._update_in_progress = False
        self._close_update_progress_dialog()
        if message and show_message:
            self.show_message_box(self._update_translate("settings.update_btn"), message)
