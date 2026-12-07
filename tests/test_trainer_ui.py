from __future__ import annotations

from types import SimpleNamespace

from PyQt6 import QtCore, QtWidgets

from astrakeys_app.keyboard_input import KeyboardInputRouter
from astrakeys_ui.trainer import TrainerPanel


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _translate(message, **values):
    return message.format(**values) if values else message


class FakeBot:
    def __init__(self, playlist=None):
        self.playlist = playlist or [
            ("Practice phrase", "q [we] r"),
            ("Second phrase", "t y"),
            ("Empty phrase", "   "),
        ]
        self.playing = False
        self.is_playback = False
        self.stop_transport_calls = 0

    def stop_transport(self):
        self.stop_transport_calls += 1
        self.playing = False
        self.is_playback = False


class _TrainingEventRelay(QtCore.QObject):
    note_event = QtCore.pyqtSignal(str, str, float)


class _FakeKeyboardBackend:
    def __init__(self):
        self.key = SimpleNamespace(
            ctrl_l=SimpleNamespace(name="ctrl_l"),
            ctrl_r=SimpleNamespace(name="ctrl_r"),
            alt_l=SimpleNamespace(name="alt_l"),
            alt_r=SimpleNamespace(name="alt_r"),
            shift_l=SimpleNamespace(name="shift_l"),
            shift_r=SimpleNamespace(name="shift_r"),
        )
        self.on_press = None
        self.on_release = None

    @property
    def listener_available(self):
        return True

    def listen(self, *, on_press, on_release):
        self.on_press = on_press
        self.on_release = on_release
        return True


def _panel(bot=None):
    _app()
    return TrainerPanel(bot or FakeBot(), translate=_translate)


def _dispose(panel):
    panel.close()
    panel.deleteLater()
    _app().processEvents()


def test_trainer_refreshes_only_nonempty_playlist_entries_and_disables_empty_song():
    panel = _panel()

    assert panel.song_combo.count() == 3
    assert panel.start_btn.isEnabled()

    panel.song_combo.setCurrentIndex(2)

    assert not panel.start_btn.isEnabled()
    assert panel.feedback_label.text() == "trainer.no_song"

    _dispose(panel)


def test_trainer_scores_notes_wrong_inputs_and_finishes_the_selected_fragment():
    panel = _panel()
    panel.count_spin.setValue(3)
    panel.toggle_training()

    assert panel._active
    assert panel.target_label.text() == "q"
    assert panel.start_btn.text() == "trainer.stop"

    panel.handle_keyboard_event("x", "press", 1.0)
    assert panel._session.wrong == 1
    assert panel.wrong_label.text() == "✕ 1"

    panel.handle_keyboard_event("q", "press", 1.1)
    assert panel._session.correct == 1
    assert panel.target_label.text() == "we"

    panel.handle_keyboard_event("w", "press", 1.2)
    assert panel.partial_label.text() == "trainer.chord_partial"
    assert panel._session.pending_keys == ("w",)

    panel.handle_keyboard_event("e", "press", 1.25)
    assert panel._session.correct == 2
    assert panel.target_label.text() == "r"
    assert panel.partial_label.text() == ""

    panel.handle_keyboard_event("r", "press", 1.5)
    assert panel._session.completed
    assert panel._active is False
    assert panel.start_btn.text() == "trainer.start"
    assert panel.feedback_label.text() == "trainer.completed"
    assert panel.progress.value() == 100

    _dispose(panel)


def test_trainer_stops_autoplay_before_accepting_practice_input():
    bot = FakeBot()
    bot.playing = True
    panel = _panel(bot)

    panel.toggle_training()

    assert bot.stop_transport_calls == 1
    assert bot.playing is False
    assert panel._active is True
    assert panel.target_label.text() == "q"

    _dispose(panel)


def test_trainer_reports_transport_stop_failure_without_starting():
    bot = FakeBot()
    bot.playing = True

    def fail_to_stop():
        bot.stop_transport_calls += 1
        raise RuntimeError("device is busy")

    bot.stop_transport = fail_to_stop
    panel = _panel(bot)

    panel.toggle_training()

    assert panel._active is False
    assert panel.start_btn.text() == "trainer.start"
    assert panel.feedback_label.text() == "trainer.stop_playback_first"

    _dispose(panel)


def test_keyboard_router_events_reach_trainer_through_queued_qt_signal():
    panel = _panel()
    panel.toggle_training()

    relay = _TrainingEventRelay()
    relay.note_event.connect(
        panel.handle_keyboard_event,
        QtCore.Qt.ConnectionType.QueuedConnection,
    )
    backend = _FakeKeyboardBackend()
    router = KeyboardInputRouter(
        backend=backend,
        get_hotkeys=dict,
        get_pedal_keys=lambda: (),
        on_hotkey=lambda _action: None,
        on_pedal_state=lambda _down: None,
        on_note_event=lambda key, action: relay.note_event.emit(
            key, action, 12.5
        ),
    )
    assert router.run() is True

    backend.on_press(SimpleNamespace(char="q", name=None, vk=None))
    _app().processEvents()

    assert panel._session.correct == 1
    assert panel.target_label.text() == "we"
    assert panel.feedback_label.text() == "trainer.correct"

    _dispose(panel)


def test_trainer_stops_listening_when_autoplay_or_midi_starts():
    bot = FakeBot()
    panel = _panel(bot)

    panel.handle_keyboard_event("q", "press", 1.0)
    assert panel._session is None

    panel.toggle_training()
    panel.handle_keyboard_event("q", "release", 1.1)
    assert panel._session.correct == 0

    bot.playing = True
    panel.handle_keyboard_event("q", "press", 1.2)
    assert panel._session.correct == 0
    assert panel._active is False
    assert panel.feedback_label.text() == "trainer.stop_playback_first"

    bot.playing = False
    panel.toggle_training()
    bot.is_playback = True
    panel.handle_keyboard_event("q", "press", 1.3)
    assert panel._session.correct == 0
    assert panel._active is False
    assert panel.feedback_label.text() == "trainer.stop_playback_first"

    bot.is_playback = False
    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 1.4)
    assert panel._session.correct == 1

    _dispose(panel)


def test_restart_training_stops_autoplay_before_reactivating():
    bot = FakeBot()
    panel = _panel(bot)
    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 1.0)
    panel.stop_training()

    bot.playing = True
    panel.restart_training()

    assert bot.stop_transport_calls == 1
    assert bot.playing is False
    assert panel._active is True
    assert panel._session.index == 0
    assert panel.feedback_label.text() == "trainer.listening"

    _dispose(panel)


def test_trainer_stops_on_song_change_and_can_restart_a_completed_session():
    panel = _panel()
    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 1.0)

    assert panel._active
    panel.song_combo.setCurrentIndex(1)

    assert panel._active is False
    assert panel.start_btn.text() == "trainer.start"
    assert panel.feedback_label.text() == "trainer.song_ready"

    panel.toggle_training()
    panel.handle_keyboard_event("t", "press", 2.0)
    panel.handle_keyboard_event("y", "press", 2.2)

    assert panel._session.completed
    assert panel._active is False

    panel.restart_training()
    assert panel._active is True
    assert panel._session.index == 0
    assert panel._session.correct == 0
    assert panel.target_label.text() == "t"

    panel.deactivate()
    assert panel._active is False

    _dispose(panel)


def test_trainer_retranslates_controls_and_preserves_live_session_state():
    translations = {"trainer.title": "Practice", "trainer.stop": "Stop now"}
    panel = TrainerPanel(
        FakeBot(),
        translate=lambda message, **values: translations.get(message, message).format(**values)
        if values else translations.get(message, message),
    )
    panel.toggle_training()
    panel.retranslate()

    assert panel.heading_label.text() == "Practice"
    assert panel.start_btn.text() == "Stop now"
    assert panel.feedback_label.text() == "trainer.listening"

    _dispose(panel)


def test_trainer_start_note_and_count_limit_the_practice_fragment():
    panel = _panel()
    panel.start_spin.setValue(2)
    panel.count_spin.setValue(1)
    panel.toggle_training()

    assert panel._session is not None
    assert len(panel._session.notes) == 1
    assert panel.target_label.text() == "we"

    _dispose(panel)

def test_trainer_accuracy_is_undefined_until_the_first_attempt():
    panel = _panel(FakeBot(playlist=[
        ("Practice phrase", "q"),
        ("Second phrase", "w"),
    ]))

    assert panel.accuracy_label.text() == "—"

    panel.toggle_training()
    assert panel.accuracy_label.text() == "—"

    panel.handle_keyboard_event("q", "press", 10.0)
    assert panel.accuracy_label.text() == "100%"

    _dispose(panel)


def test_trainer_selection_change_clears_previous_session_results():
    panel = _panel(FakeBot(playlist=[
        ("Practice phrase", "q"),
        ("Second phrase", "w"),
    ]))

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

    _dispose(panel)
