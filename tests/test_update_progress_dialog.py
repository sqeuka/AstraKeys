from __future__ import annotations

from PyQt6 import QtWidgets

from astrakeys_ui.update_progress import UpdateProgressDialog


def _get_application():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _translate(key: str, **_kwargs) -> str:
    return key


def test_update_progress_dialog_clamps_progress_and_updates_status():
    app = _get_application()
    dialog = UpdateProgressDialog("1.5.3", "full", translate=_translate)

    dialog.set_progress(-10)
    assert dialog.progress_bar.value() == 0
    assert dialog.percent_label.text() == "0%"

    dialog.set_progress(96)
    assert dialog.progress_bar.value() == 96
    assert dialog.percent_label.text() == "96%"
    assert dialog.status.text() == "update.progress_verifying"

    dialog.set_progress(110)
    assert dialog.progress_bar.value() == 100
    assert dialog.percent_label.text() == "100%"

    dialog.set_paused(True)
    assert dialog.pause_button.text() == "update.resume"
    assert dialog.status.text() == "update.progress_paused"

    dialog.set_paused(False)
    assert dialog.pause_button.text() == "update.pause"
    assert dialog.status.text() == "update.progress_downloading"

    dialog.set_cancelling()
    assert not dialog.pause_button.isEnabled()
    assert not dialog.cancel_button.isEnabled()
    assert dialog.status.text() == "update.progress_cancelling"

    dialog.allow_close()
    app.processEvents()


def test_update_progress_dialog_emits_pause_and_cancel_requests():
    app = _get_application()
    dialog = UpdateProgressDialog("1.5.3", "lite", translate=_translate)
    requests = []
    dialog.pause_requested.connect(lambda: requests.append("pause"))
    dialog.cancel_requested.connect(lambda: requests.append("cancel"))

    dialog.pause_button.click()
    dialog.cancel_button.click()

    assert requests == ["pause", "cancel"]

    dialog.allow_close()
    app.processEvents()


def test_update_progress_dialog_close_requests_cancel_until_allowed():
    app = _get_application()
    dialog = UpdateProgressDialog("1.5.3", "full", translate=_translate)
    cancel_requests = []
    dialog.cancel_requested.connect(lambda: cancel_requests.append(True))
    dialog.show()
    app.processEvents()

    dialog.close()
    app.processEvents()

    assert cancel_requests == [True]
    assert dialog.isVisible()

    dialog.allow_close()
    app.processEvents()

    assert not dialog.isVisible()
