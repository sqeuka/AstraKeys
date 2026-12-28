from __future__ import annotations

from threading import RLock

from PyQt6 import QtGui, QtWidgets

from astrakeys_ui.trainer import TrainerPanel


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _translate(message, **values):
    return message.format(**values) if values else message


class FakeSettingsStore:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def load(self):
        return dict(self.values)

    def update(self, values):
        self.values.update(values)
        return dict(self.values)


class FakeBot:
    def __init__(self, playlist=None, settings=None):
        self.playlist = playlist or [
            ("Practice phrase", "q [we] r"),
            ("Second phrase", "t y"),
            ("Empty phrase", "   "),
        ]
        self.playing = False
        self.is_playback = False
        self._trainer_active = False
        self._transport_command_lock = RLock()
        self.settings_store = FakeSettingsStore(settings)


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


def test_trainer_ignores_releases_inactive_input_and_input_during_autoplay():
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

    bot.playing = False
    bot.is_playback = True
    panel.handle_keyboard_event("q", "press", 1.3)
    assert panel._session.correct == 0

    bot.is_playback = False
    panel.handle_keyboard_event("q", "press", 1.4)
    assert panel._session.correct == 1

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



def test_trainer_waits_for_timed_key_release_and_reports_hold_accuracy():
    panel = _panel(FakeBot(playlist=[
        (
            "Timed phrase",
            "\x03TIMED\x03q {0ms press} q {200ms release}",
        ),
    ]))

    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 10.0)
    assert panel._session.correct == 0
    assert panel.partial_label.text() == "trainer.await_release"

    panel.handle_keyboard_event("q", "release", 10.18)
    assert panel._session.correct == 1
    assert panel._session.completed
    assert panel.duration_label.text() == "trainer.duration_score"
    _dispose(panel)


def test_trainer_does_not_grade_a_timed_note_when_released_after_stop():
    panel = _panel(FakeBot(playlist=[
        (
            "Timed phrase",
            "\x03TIMED\x03q {0ms press} q {200ms release}",
        ),
    ]))
    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 10.0)
    panel.stop_training()
    panel.handle_keyboard_event("q", "release", 10.2)

    assert panel._session.correct == 0
    assert panel._session.duration_scored == 0
    _dispose(panel)




def test_trainer_floating_overlay_tracks_modifier_groups_and_hides_on_finish():
    panel = _panel(FakeBot(playlist=[
        ("Modifier chord", "[d~sJG]"),
    ]))

    panel.toggle_training()

    assert panel.notes_overlay.isWindow()
    assert panel.notes_overlay.current_label.text() == "Ctrl+s  →  Shift+JG  →  d"
    assert panel.notes_overlay.isVisible()

    panel.handle_keyboard_event("d", "press", 1.0, frozenset())
    assert panel._session.wrong == 1

    panel.handle_keyboard_event("s", "press", 1.1, frozenset({"ctrl"}))
    assert panel._session.current_group == (
        frozenset({"shift"}), ("J", "G")
    )

    panel.handle_keyboard_event("J", "press", 1.2, frozenset({"shift"}))
    panel.handle_keyboard_event("G", "press", 1.3, frozenset({"shift"}))
    assert panel._session.current_group == (frozenset(), ("d",))

    panel.handle_keyboard_event("d", "press", 1.4, frozenset())
    assert panel._session.completed
    assert not panel.notes_overlay.isVisible()

    _dispose(panel)



def test_trainer_feedback_preferences_are_validated_and_persisted():
    bot = FakeBot(
        settings={
            "trainer_feedback_mode": "none",
            "trainer_feedback_color": "#123456",
        }
    )
    panel = _panel(bot)

    assert panel.feedback_mode_combo.currentData() == "none"
    assert panel._feedback_color == "#123456"
    assert panel.feedback_color_button.isHidden()

    panel.feedback_mode_combo.setCurrentIndex(
        panel.feedback_mode_combo.findData("flash")
    )
    assert not panel.feedback_color_button.isHidden()
    assert bot.settings_store.values["trainer_feedback_mode"] == "flash"

    assert panel._set_feedback_color(QtGui.QColor("#2468ac")) is True
    assert panel._feedback_color == "#2468ac"
    assert bot.settings_store.values["trainer_feedback_color"] == "#2468ac"

    _dispose(panel)


def test_trainer_feedback_invalid_settings_fall_back_to_safe_defaults():
    panel = _panel(
        FakeBot(
            settings={
                "trainer_feedback_mode": [],
                "trainer_feedback_color": "not-a-color",
            }
        )
    )

    assert panel.feedback_mode_combo.currentData() == "sound_text"
    assert panel._feedback_color == "#e06b6b"
    assert panel.feedback_color_button.isHidden()

    _dispose(panel)


def test_trainer_feedback_modes_use_sound_text_flash_or_no_feedback():
    panel = _panel()
    sound_calls = []
    panel._play_feedback_sound = lambda: sound_calls.append("beep")
    panel.toggle_training()

    panel.handle_keyboard_event("x", "press", 1.0)
    assert panel.feedback_label.text() == "trainer.wrong"
    assert sound_calls == ["beep"]

    panel._set_feedback_color(QtGui.QColor("#2468ac"))
    panel.feedback_mode_combo.setCurrentIndex(
        panel.feedback_mode_combo.findData("flash")
    )
    panel.handle_keyboard_event("x", "press", 1.1)

    assert panel.feedback_label.text() == ""
    assert panel._feedback_flash is not None
    assert not panel._feedback_flash.isHidden()
    assert "rgba(36, 104, 172, 76)" in panel._feedback_flash.styleSheet()
    assert sound_calls == ["beep"]

    panel._feedback_flash_animation.stop()
    panel._feedback_flash.hide()
    panel.feedback_mode_combo.setCurrentIndex(
        panel.feedback_mode_combo.findData("none")
    )
    panel.handle_keyboard_event("x", "press", 1.2)

    assert panel.feedback_label.text() == ""
    assert panel._feedback_flash.isHidden()
    assert sound_calls == ["beep"]

    _dispose(panel)


def test_trainer_refuses_to_start_while_previous_playback_worker_is_alive():
    from types import SimpleNamespace

    panel = _panel()
    panel.bot.playback_thread = SimpleNamespace(is_alive=lambda: True)

    panel.toggle_training()

    assert panel._session is None
    assert panel._active is False
    assert panel.feedback_label.text() == "trainer.playback_active"

    _dispose(panel)


def test_trainer_ignores_keyboard_events_while_previous_playback_worker_is_alive():
    from types import SimpleNamespace

    panel = _panel()
    panel.toggle_training()
    assert panel._session is not None
    panel.bot.playback_thread = SimpleNamespace(is_alive=lambda: True)

    panel.handle_keyboard_event("q", "press", 1.0)
    panel.handle_keyboard_event("q", "release", 1.2)

    assert panel._session.correct == 0
    assert panel._session.wrong == 0
    assert panel._session.index == 0

    _dispose(panel)


def test_trainer_restart_is_blocked_until_previous_playback_worker_stops():
    from types import SimpleNamespace

    panel = _panel()
    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 1.0)
    assert panel._session.correct == 1
    panel.stop_training()
    panel.bot.playback_thread = SimpleNamespace(is_alive=lambda: True)

    previous_index = panel._session.index
    panel.restart_training()

    assert panel._session.index == previous_index
    assert panel._active is False
    assert panel.feedback_label.text() == "trainer.playback_active"

    _dispose(panel)


def test_trainer_owns_and_releases_the_shared_transport_mode():
    panel = _panel()

    assert panel.bot._trainer_active is False

    panel.toggle_training()
    assert panel._active is True
    assert panel.bot._trainer_active is True

    panel.stop_training()
    assert panel._active is False
    assert panel.bot._trainer_active is False

    panel.restart_training()
    assert panel._active is True
    assert panel.bot._trainer_active is True

    panel.deactivate()
    assert panel.bot._trainer_active is False

    _dispose(panel)


def test_trainer_clears_shared_mode_when_practice_finishes():
    panel = _panel()
    panel.count_spin.setValue(1)
    panel.toggle_training()

    assert panel.bot._trainer_active is True
    panel.handle_keyboard_event("q", "press", 1.0)

    assert panel._active is False
    assert panel.bot._trainer_active is False
    assert panel.feedback_label.text() == "trainer.completed"

    _dispose(panel)


def test_trainer_state_transition_occurs_inside_shared_transport_lock():
    class TrackingLock:
        def __init__(self):
            self.held = False
            self.entries = 0

        def __enter__(self):
            assert not self.held
            self.held = True
            self.entries += 1
            return self

        def __exit__(self, _exc_type, _exc, _traceback):
            self.held = False

    panel = _panel()
    lock = TrackingLock()
    panel.bot._transport_command_lock = lock
    original_set_active = panel._set_trainer_active
    observed = []

    def record_transition(active):
        observed.append((active, lock.held))
        original_set_active(active)

    panel._set_trainer_active = record_transition
    panel.toggle_training()
    panel.stop_training()

    assert observed == [(True, True), (False, True)]
    assert lock.entries == 2
    assert lock.held is False

    _dispose(panel)


def test_trainer_does_not_start_when_old_output_routes_cannot_be_released():
    panel = _panel()
    panel.bot.release_all = lambda: False

    panel.toggle_training()

    assert panel._session is None
    assert panel._active is False
    assert panel.bot._trainer_active is False
    assert panel.feedback_label.text() == "shutdown.release_failed"

    _dispose(panel)


def test_trainer_restart_does_not_resume_when_old_output_routes_remain_held():
    panel = _panel()
    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 1.0)
    panel.stop_training()
    panel.bot.release_all = lambda: False

    previous_index = panel._session.index
    panel.restart_training()

    assert panel._session.index == previous_index
    assert panel._active is False
    assert panel.bot._trainer_active is False
    assert panel.feedback_label.text() == "shutdown.release_failed"

    _dispose(panel)




def test_trainer_shows_a_scrollable_mistake_review_after_finishing():
    panel = _panel(FakeBot(playlist=[
        ("Practice phrase", "q"),
    ]))

    assert panel.error_history_frame.isHidden()
    panel.toggle_training()
    panel.handle_keyboard_event("x", "press", 1.0)
    panel.handle_keyboard_event("q", "press", 1.1)

    assert panel._session.completed
    assert not panel.error_history_frame.isHidden()
    assert panel.error_history_list.count() == 1
    assert panel.error_history_list.item(0).text() == "trainer.error_key"
    assert panel.error_history_list.maximumHeight() == 132

    _dispose(panel)


def test_trainer_shows_an_empty_review_when_a_phrase_is_completed_without_mistakes():
    panel = _panel(FakeBot(playlist=[
        ("Practice phrase", "q"),
    ]))

    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 1.0)

    assert panel._session.completed
    assert not panel.error_history_frame.isHidden()
    assert panel.error_history_list.count() == 1
    assert panel.error_history_list.item(0).text() == (
        "trainer.error_history_empty"
    )

    _dispose(panel)


def test_trainer_clears_the_mistake_review_when_the_song_changes():
    panel = _panel(FakeBot(playlist=[
        ("Practice phrase", "q"),
        ("Second phrase", "w"),
    ]))

    panel.toggle_training()
    panel.handle_keyboard_event("x", "press", 1.0)
    panel.handle_keyboard_event("q", "press", 1.1)

    assert panel.error_history_list.count() == 1
    assert not panel.error_history_frame.isHidden()

    panel.song_combo.setCurrentIndex(1)

    assert panel.error_history_list.count() == 0
    assert panel.error_history_frame.isHidden()

    _dispose(panel)



def test_trainer_error_review_explains_early_or_late_rhythm():
    panel = _panel(FakeBot(playlist=[
        (
            "Timed phrase",
            (
                "\x03TIMED\x03q {0ms press} q {100ms release} "
                "w {500ms press} w {600ms release}"
            ),
        ),
    ]))

    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 10.0)
    panel.handle_keyboard_event("q", "release", 10.1)
    panel.handle_keyboard_event("w", "press", 10.2)
    panel.handle_keyboard_event("w", "release", 10.3)

    assert panel._session.completed
    assert panel.error_history_list.count() == 1
    assert panel.error_history_list.item(0).text() == "trainer.error_timing"

    _dispose(panel)


def test_trainer_error_review_identifies_the_key_with_an_incorrect_hold():
    panel = _panel(FakeBot(playlist=[
        (
            "Timed phrase",
            "\x03TIMED\x03q {0ms press} q {200ms release}",
        ),
    ]))

    panel.toggle_training()
    panel.handle_keyboard_event("q", "press", 1.0)
    panel.handle_keyboard_event("q", "release", 1.1)
    assert panel._session.wrong == 1

    panel.handle_keyboard_event("q", "press", 2.0)
    panel.handle_keyboard_event("q", "release", 2.18)

    assert panel._session.completed
    assert panel.error_history_list.count() == 1
    assert panel.error_history_list.item(0).text() == (
        "trainer.error_duration"
    )

    _dispose(panel)


def test_trainer_restart_clears_the_previous_mistake_review():
    panel = _panel(FakeBot(playlist=[
        ("Practice phrase", "q"),
    ]))

    panel.toggle_training()
    panel.handle_keyboard_event("x", "press", 1.0)
    panel.stop_training()

    assert panel.error_history_list.count() == 1
    assert not panel.error_history_frame.isHidden()

    panel.restart_training()

    assert panel._active
    assert panel.error_history_list.count() == 0
    assert panel.error_history_frame.isHidden()

    _dispose(panel)
