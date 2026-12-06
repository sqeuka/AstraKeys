from __future__ import annotations

from PyQt6 import QtWidgets

from astrakeys_ui.trainer import TrainerPanel


def _translate(message, **values):
    return message.format(**values) if values else message


class FakeBot:
    def __init__(self):
        self.playlist = [("Practice phrase", "q"), ("Second phrase", "w")]
        self.playing = False
        self.is_playback = False


def test_trainer_accuracy_is_undefined_until_the_first_attempt():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    panel = TrainerPanel(FakeBot(), translate=_translate)

    assert panel.accuracy_label.text() == "—"

    panel.toggle_training()
    assert panel.accuracy_label.text() == "—"

    panel.handle_keyboard_event("q", "press", 10.0)
    assert panel.accuracy_label.text() == "100%"

    panel.deleteLater()
    app.processEvents()


def test_trainer_selection_change_clears_previous_session_results():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    panel = TrainerPanel(FakeBot(), translate=_translate)

    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 20.0)
    assert panel.accuracy_label.text() == "100%"
    assert panel.correct_label.text() == "✓ 1"
    assert panel.restart_btn.isEnabled()

    panel.song_combo.setCurrentIndex(1)

    assert panel._session is None
    assert panel.accuracy_label.text() == "—"
    assert panel.correct_label.text() == "✓ 0"
    assert panel.wrong_label.text() == "✕ 0"
    assert panel.progress.value() == 0
    assert panel.target_label.text() == "—"
    assert panel.partial_label.text() == ""
    assert not panel.restart_btn.isEnabled()
    assert panel.feedback_label.text() == "trainer.song_ready"

    panel.deleteLater()
    app.processEvents()
