from __future__ import annotations

import threading

from astrakeys_app.update_controller import UpdateControllerMixin


class _Dialog:
    def __init__(self):
        self.progress_bar = object()
        self.paused = []
        self.cancelling = False
        self.closed = False

    def set_paused(self, paused):
        self.paused.append(paused)

    def set_cancelling(self):
        self.cancelling = True

    def allow_close(self):
        self.closed = True


class _Host(UpdateControllerMixin):
    def __init__(self, *, packaged=False, build_flavor="full"):
        self.messages = []
        self._configure_update_controller(
            translate=lambda key, **kwargs: key.format(**kwargs) if kwargs else key,
            update_supported=packaged,
            build_flavor=build_flavor,
            current_version="1.5.4",
            select_release=lambda releases, flavor: releases[0] if releases else None,
            version_parser=lambda version: tuple(int(part) for part in version.split(".")),
            selection_dialog_factory=lambda *_args: None,
            progress_dialog_factory=lambda *_args: _Dialog(),
            release_worker_factory=lambda: object(),
            download_worker_factory=lambda *_args, **_kwargs: object(),
            replace_and_restart=lambda *_args: None,
        )

    def show_message_box(self, title, message):
        self.messages.append((title, message))


def test_update_controller_initializes_isolated_state_and_dependencies():
    host = _Host(packaged=True, build_flavor="lite")

    assert host._update_supported is True
    assert host._build_flavor == "lite"
    assert host._current_version == "1.5.4"
    assert host._update_in_progress is False
    assert host._update_automatic is False
    assert host._release_lookup_thread is None
    assert host._update_download_thread is None
    assert host._update_dialog is None
    assert host.update_progress is None


def test_update_check_is_disabled_for_source_runs_but_automatic_check_is_silent():
    host = _Host(packaged=False)

    host.gui_update_client()

    assert host.messages == [
        (
            "update.error",
            "update.windows_only",
        )
    ]
    host.messages.clear()
    host.gui_update_client(automatic=True)
    assert host.messages == []


def test_update_pause_resume_and_cancel_forward_state_to_dialog():
    host = _Host(packaged=True)
    host._update_pause_event = threading.Event()
    host._update_pause_event.set()
    host._update_cancel_event = threading.Event()
    dialog = _Dialog()
    host._update_dialog = dialog

    host.toggle_update_pause()
    assert not host._update_pause_event.is_set()
    assert dialog.paused == [True]

    host.toggle_update_pause()
    assert host._update_pause_event.is_set()
    assert dialog.paused == [True, False]

    host.cancel_update_download()
    assert host._update_cancel_event.is_set()
    assert dialog.cancelling is True


def test_finish_update_closes_progress_dialog_and_reports_optional_message():
    host = _Host(packaged=True)
    dialog = _Dialog()
    host._update_in_progress = True
    host._update_dialog = dialog
    host.update_progress = dialog.progress_bar

    host._finish_update("Update is current", show_message=True)

    assert host._update_in_progress is False
    assert host._update_dialog is None
    assert host.update_progress is None
    assert dialog.closed is True
    assert host.messages == [("settings.update_btn", "Update is current")]


def test_automatic_catalog_check_downloads_only_a_newer_matching_edition():
    host = _Host(packaged=True, build_flavor="lite")
    host._update_automatic = True
    release = {"version": "1.5.5", "version_tuple": (1, 5, 5)}
    started = []
    host._start_update_download = lambda value, flavor: started.append((value, flavor))

    host._on_update_catalog_loaded([release], "")

    assert started == [(release, "lite")]
    assert host._update_in_progress is False


def test_automatic_catalog_check_finishes_without_download_for_current_version():
    host = _Host(packaged=True)
    host._update_automatic = True
    release = {"version": "1.5.4", "version_tuple": (1, 5, 4)}
    started = []
    host._start_update_download = lambda *args: started.append(args)
    host._update_in_progress = True

    host._on_update_catalog_loaded([release], "")

    assert started == []
    assert host._update_in_progress is False



def test_old_release_lookup_thread_cannot_clear_a_newer_thread_reference():
    host = _Host(packaged=True)
    old_thread = object()
    current_thread = object()
    current_worker = object()
    host._release_lookup_thread = current_thread
    host._release_lookup_worker = current_worker

    host._clear_release_lookup_thread_if_current(old_thread)

    assert host._release_lookup_thread is current_thread
    assert host._release_lookup_worker is current_worker

    host._clear_release_lookup_thread_if_current(current_thread)
    assert host._release_lookup_thread is None
    assert host._release_lookup_worker is None


def test_old_download_thread_cannot_clear_a_newer_thread_reference():
    host = _Host(packaged=True)
    old_thread = object()
    current_thread = object()
    current_worker = object()
    host._update_download_thread = current_thread
    host._update_download_worker = current_worker

    host._clear_update_download_thread_if_current(old_thread)

    assert host._update_download_thread is current_thread
    assert host._update_download_worker is current_worker

    host._clear_update_download_thread_if_current(current_thread)
    assert host._update_download_thread is None
    assert host._update_download_worker is None
