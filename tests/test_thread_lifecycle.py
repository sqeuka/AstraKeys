from __future__ import annotations

import time

from PyQt6 import QtCore, QtWidgets

from astrakeys_ui.thread_lifecycle import ThreadShutdownGate


class _FakeCloseEvent:
    def __init__(self):
        self.ignored = False

    def ignore(self):
        self.ignored = True


class _ShortWorkerThread(QtCore.QThread):
    def run(self):
        time.sleep(0.03)


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_close_gate_defers_widget_close_until_all_workers_finish():
    application = _app()
    owner = QtWidgets.QWidget()
    callback_calls = []
    gate = ThreadShutdownGate(owner, lambda: callback_calls.append("close"))
    first = _ShortWorkerThread()
    second = _ShortWorkerThread()
    first.start()
    second.start()
    event = _FakeCloseEvent()

    assert gate.defer(event, [first, second, first]) is True
    assert event.ignored is True
    assert gate.waiting is True
    assert callback_calls == []

    assert first.wait(1000)
    assert second.wait(1000)
    deadline = time.monotonic() + 1.0
    while gate.waiting and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(0.005)

    assert gate.waiting is False
    assert callback_calls == ["close"]
    owner.close()
    owner.deleteLater()
    application.processEvents()


def test_main_window_shutdown_closes_modal_converter_dialog():
    from types import SimpleNamespace

    from AstraKeys import BotGUI

    calls = []
    dialog = SimpleNamespace(close=lambda: calls.append("closed"))
    host = SimpleNamespace(_converter_dialog=dialog)

    BotGUI._close_converter_dialog_for_shutdown(host)

    assert calls == ["closed"]


def test_main_window_shutdown_inventory_includes_converter_thread():
    from types import SimpleNamespace

    from AstraKeys import BotGUI

    application = _app()
    owner = QtWidgets.QWidget()
    converter_thread = _ShortWorkerThread()
    converter_thread.start()
    host = SimpleNamespace(
        _shared_catalog_thread=None,
        playlist_controller=None,
        _release_lookup_thread=None,
        _update_download_thread=None,
        _converter_dialog=SimpleNamespace(_thread=converter_thread),
    )

    threads = BotGUI._application_background_threads(host)

    assert converter_thread in threads
    converter_thread.quit()
    assert converter_thread.wait(1000)
    owner.close()
    owner.deleteLater()
    application.processEvents()


def test_close_gate_does_not_intercept_when_no_worker_is_running():
    _app()
    owner = QtWidgets.QWidget()
    gate = ThreadShutdownGate(owner, lambda: None)
    event = _FakeCloseEvent()

    assert gate.defer(event, []) is False
    assert event.ignored is False

    owner.close()
    owner.deleteLater()
