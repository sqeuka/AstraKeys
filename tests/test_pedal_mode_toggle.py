from __future__ import annotations

from threading import Event, Lock
from types import SimpleNamespace

from PyQt6 import QtWidgets

from AstraKeys import BotGUI, RobloxPianoBot


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_bot_set_play_with_pedal_updates_state_persists_and_notifies_once():
    saved = []
    updated = []
    bot = SimpleNamespace(
        auto_play_no_pedal=True,
        _pedal_mode_generation=0,
        save_app_settings=lambda: saved.append(True),
        _gui_update=lambda: updated.append(True),
    )

    assert RobloxPianoBot.set_play_with_pedal(bot, True) is True
    assert bot.auto_play_no_pedal is False
    assert bot._pedal_mode_generation == 1
    assert saved == [True]
    assert updated == [True]

    # Re-applying the current state is idempotent and does not create a
    # spurious mode edge that could interrupt the active chord.
    assert RobloxPianoBot.set_play_with_pedal(bot, True) is False
    assert bot._pedal_mode_generation == 1
    assert saved == [True]
    assert updated == [True]

    assert RobloxPianoBot.set_play_with_pedal(bot, False) is True
    assert bot.auto_play_no_pedal is True
    assert bot._pedal_mode_generation == 2
    assert saved == [True, True]
    assert updated == [True, True]


def test_ui_pedal_checkbox_round_trips_both_directions_and_tempo_visibility():
    _app()
    bot = SimpleNamespace(auto_play_no_pedal=False)
    bot_states = []

    def set_play_with_pedal(enabled):
        bot_states.append(bool(enabled))
        bot.auto_play_no_pedal = not bool(enabled)
        return True

    bot.set_play_with_pedal = set_play_with_pedal
    checkbox = QtWidgets.QCheckBox()
    bpm_widget = QtWidgets.QWidget()
    updates = []
    host = SimpleNamespace(
        bot=bot,
        play_with_pedal_check=checkbox,
        bpm_controls_widget=bpm_widget,
        refresh=lambda: updates.append(True),
    )
    host._update_pedal_bpm_visibility = (
        lambda: BotGUI._update_pedal_bpm_visibility(host)
    )
    host._sync_pedal_mode_ui = lambda: BotGUI._sync_pedal_mode_ui(host)

    # Initial state reflects the persistent bot state.
    BotGUI._sync_pedal_mode_ui(host)
    assert checkbox.isChecked() is True
    assert bpm_widget.isHidden() is True

    BotGUI._on_play_with_pedal_toggled(host, False)
    assert bot.auto_play_no_pedal is True
    assert checkbox.isChecked() is False
    assert bpm_widget.isHidden() is False

    BotGUI._on_play_with_pedal_toggled(host, True)
    assert bot.auto_play_no_pedal is False
    assert checkbox.isChecked() is True
    assert bpm_widget.isHidden() is True
    assert bot_states == [False, True]
    assert len(updates) == 2


def test_pedal_watchdog_releases_latched_pedal_during_timed_notes(monkeypatch):
    polled = []
    pedal_edges = []
    stop_event = Event()

    class FakeKeyStateBackend:
        available = True

        @staticmethod
        def any_pressed(keys):
            polled.append(set(keys))
            return False

    host = SimpleNamespace(
        key_state_backend=FakeKeyStateBackend(),
        playing=False,
        is_playback=True,
        hold_star=True,
        pedal_keys={"-"},
        _set_pedal_state=pedal_edges.append,
    )

    def stop_after_one_poll(_seconds):
        stop_event.set()

    monkeypatch.setattr("AstraKeys.time.sleep", stop_after_one_poll)
    RobloxPianoBot._pedal_watchdog(host, stop_event)

    assert polled == [{"-"}]
    assert pedal_edges == [False]


def test_pedal_watchdog_clears_a_missed_pedal_release_while_idle(monkeypatch):
    polled = []
    pedal_edges = []
    stop_event = Event()

    class FakeKeyStateBackend:
        available = True

        @staticmethod
        def any_pressed(keys):
            polled.append(set(keys))
            return False

    host = SimpleNamespace(
        key_state_backend=FakeKeyStateBackend(),
        playing=False,
        is_playback=False,
        hold_star=True,
        pedal_keys={"-"},
        _set_pedal_state=pedal_edges.append,
    )

    def stop_after_idle_poll(_seconds):
        stop_event.set()

    monkeypatch.setattr("AstraKeys.time.sleep", stop_after_idle_poll)
    RobloxPianoBot._pedal_watchdog(host, stop_event)

    assert polled == [{"-"}]
    assert pedal_edges == [False]


def test_pedal_watchdog_detects_pedal_down_while_idle(monkeypatch):
    polled = []
    pedal_edges = []
    stop_event = Event()

    class FakeKeyStateBackend:
        available = True

        @staticmethod
        def any_pressed(keys):
            polled.append(set(keys))
            return True

    host = SimpleNamespace(
        key_state_backend=FakeKeyStateBackend(),
        playing=False,
        is_playback=False,
        hold_star=False,
        pedal_keys={"-"},
        _set_pedal_state=pedal_edges.append,
    )

    def stop_after_idle_poll(_seconds):
        stop_event.set()

    monkeypatch.setattr("AstraKeys.time.sleep", stop_after_idle_poll)
    RobloxPianoBot._pedal_watchdog(host, stop_event)

    assert polled == [{"-"}]
    assert pedal_edges == [True]


def test_stop_transport_routes_pedal_up_through_the_shared_edge_handler():
    calls = []
    host = SimpleNamespace(
        playing=True,
        freeze_note=True,
        _force_release_all=True,
        _log_play_end=lambda: calls.append("log"),
        stop_playback=lambda: calls.append("stop"),
        _set_pedal_state=lambda pressed: calls.append(("pedal", pressed)),
        release_all=lambda: calls.append("release_all"),
    )

    RobloxPianoBot.stop_transport(host)

    assert host.playing is False
    assert host.freeze_note is False
    assert host._force_release_all is False
    assert calls == [
        "log",
        "stop",
        ("pedal", False),
        "release_all",
    ]



def test_pedal_release_does_not_override_selected_no_pedal_automatic_mode():
    from threading import RLock

    forced = []
    host = SimpleNamespace(
        hold_star=True,
        _pedal_generation=3,
        _pedal_state_lock=RLock(),
        _pedal_pressed_at=1.0,
        _pedal_pressed_generation=3,
        _pedal_released_at=None,
        _pedal_release_times={},
        auto_play_no_pedal=True,
        mode=1,
        playing=True,
        is_playback=False,
        _force_release_all=False,
        _force_release_everything=lambda: forced.append(True),
    )

    RobloxPianoBot._set_pedal_state(host, False)

    assert host.hold_star is False
    assert host._pedal_generation == 4
    assert host._force_release_all is False
    assert forced == []


def test_pedal_release_still_releases_notes_in_selected_pedal_mode():
    from threading import RLock

    forced = []
    host = SimpleNamespace(
        hold_star=True,
        _pedal_generation=3,
        _pedal_state_lock=RLock(),
        _pedal_pressed_at=1.0,
        _pedal_pressed_generation=3,
        _pedal_released_at=None,
        _pedal_release_times={},
        auto_play_no_pedal=False,
        mode=1,
        playing=True,
        is_playback=False,
        _force_release_all=False,
        _force_release_everything=lambda: forced.append(True),
    )

    RobloxPianoBot._set_pedal_state(host, False)

    assert host.hold_star is False
    assert host._pedal_generation == 4
    assert host._force_release_all is True
    assert forced == [True]



def test_randomized_mode_does_not_stagger_pedal_bound_text_chords():
    calls = []

    host = SimpleNamespace(
        mode=2,
        hold_star=True,
        _pedal_generation=7,
        _pedal_state_lock=Lock(),
        _press_chord_with_delays=lambda *_args, **_kwargs: calls.append("delayed"),
        _press_chord=lambda keys: calls.append(("press", tuple(keys))),
        keyboard=None,
        _ctrl_active=False,
        _release_ctrl=lambda: calls.append("release_ctrl"),
    )

    result = RobloxPianoBot._press_chord_groups(
        host,
        ["q", "w"],
        [],
        pedal_bound=True,
        expected_pedal_generation=7,
    )

    assert result == {"q": 0.0, "w": 0.0}
    assert calls == [("press", ("q", "w"))]



def test_pedal_bound_text_chord_rejects_a_stale_pedal_generation():
    calls = []
    host = SimpleNamespace(
        mode=2,
        hold_star=True,
        _pedal_generation=8,
        _pedal_state_lock=Lock(),
        _press_chord_with_delays=lambda *_args, **_kwargs: calls.append("delayed"),
        _press_chord=lambda keys: calls.append(("press", tuple(keys))),
        keyboard=None,
        _ctrl_active=False,
        _release_ctrl=lambda: calls.append("release_ctrl"),
    )

    result = RobloxPianoBot._press_chord_groups(
        host,
        ["q", "w"],
        [],
        pedal_bound=True,
        expected_pedal_generation=7,
    )

    assert result == {}
    assert calls == []



def test_pedal_hold_wait_has_no_automatic_release_timeout(monkeypatch):
    sleeps = []
    forced_releases = []
    host = SimpleNamespace(
        hold_star=True,
        playing=True,
        restart=False,
        freeze_note=False,
        _set_pedal_state=lambda down: forced_releases.append(bool(down)),
    )

    def keep_pedal_down(_seconds):
        sleeps.append(True)
        if len(sleeps) == 3:
            host.hold_star = False

    monkeypatch.setattr("AstraKeys.time.sleep", keep_pedal_down)

    RobloxPianoBot._wait_pedal_release(host)

    assert len(sleeps) == 3
    assert forced_releases == []



def test_select_song_resumes_text_playback_from_the_new_song():
    from threading import RLock

    calls = []
    bot = SimpleNamespace(
        playlist=[("One", "q"), ("Two", "w")],
        song_index=0,
        song_name="One",
        song="q",
        playing=True,
        is_playback=False,
        note_index=8,
        frozen_note_index=4,
        progress=60,
        playback_start_index=6,
        current_transpose=0,
        initial_transpose=0,
        lock=RLock(),
        _song_generation=3,
        _log_play_end=lambda: calls.append("log_end"),
        _notify_song_changed=lambda: RobloxPianoBot._notify_song_changed(bot),
        _reset_ctrl_state=lambda: calls.append("reset_ctrl"),
        _apply_song_profile=lambda: calls.append("profile"),
        _gui_update=lambda: calls.append("gui"),
    )

    assert RobloxPianoBot.select_song(bot, 1) is True
    assert (bot.song_index, bot.song_name, bot.song) == (1, "Two", "w")
    assert (bot.note_index, bot.frozen_note_index, bot.progress) == (0, 0, 0)
    assert bot.playback_start_index == 0
    assert bot.playing is True
    assert bot._song_generation == 4
    assert calls == ["log_end", "reset_ctrl", "profile", "gui"]


def test_select_song_keeps_old_song_when_timed_worker_does_not_stop():
    from threading import RLock

    calls = []
    bot = SimpleNamespace(
        playlist=[("One", "q"), ("Two", "w")],
        song_index=0,
        song_name="One",
        song="q",
        playing=False,
        is_playback=True,
        note_index=5,
        frozen_note_index=2,
        progress=50,
        playback_start_index=4,
        current_transpose=0,
        initial_transpose=0,
        lock=RLock(),
        _song_generation=7,
        stop_playback=lambda: calls.append("stop") or False,
        _log_play_end=lambda: calls.append("log_end"),
        _notify_song_changed=lambda: RobloxPianoBot._notify_song_changed(bot),
        _reset_ctrl_state=lambda: calls.append("reset_ctrl"),
        _apply_song_profile=lambda: calls.append("profile"),
        _gui_update=lambda: calls.append("gui"),
    )

    assert RobloxPianoBot.select_song(bot, 1) is False
    assert (bot.song_index, bot.song_name, bot.song) == (0, "One", "q")
    assert (bot.note_index, bot.frozen_note_index, bot.progress) == (5, 2, 50)
    assert bot.playback_start_index == 4
    assert bot._song_generation == 7
    assert calls == ["stop", "gui"]



def test_select_song_waits_for_active_key_dispatch_and_clears_stale_transport_state():
    from threading import Event, Lock, RLock, Thread

    class ObservedLock:
        def __init__(self):
            self.inner = Lock()
            self.enter_attempted = Event()

        def __enter__(self):
            self.enter_attempted.set()
            self.inner.acquire()
            return self

        def __exit__(self, _exc_type, _exc, _traceback):
            self.inner.release()
            return False

    song_lock = ObservedLock()
    song_lock.inner.acquire()
    bot = SimpleNamespace(
        playlist=[("One", "q"), ("Two", "w")],
        song_index=0,
        song_name="One",
        song="q",
        playing=True,
        is_playback=False,
        note_index=4,
        frozen_note_index=3,
        progress=60,
        playback_start_index=2,
        current_transpose=0,
        initial_transpose=0,
        freeze_note=True,
        restart=True,
        skip_notes=9,
        _force_release_all=True,
        _song_generation=6,
        _song_state_lock=song_lock,
        lock=RLock(),
        _log_play_end=lambda: None,
        _notify_song_changed=lambda: RobloxPianoBot._notify_song_changed(bot),
        _reset_ctrl_state=lambda: None,
        _apply_song_profile=lambda: None,
        _gui_update=lambda: None,
    )
    result = []
    worker = Thread(
        target=lambda: result.append(RobloxPianoBot.select_song(bot, 1)),
        daemon=True,
    )

    worker.start()
    assert song_lock.enter_attempted.wait(timeout=1.0)

    # The selection has reached the lock but cannot replace the old song
    # while the old worker is inside its final key-dispatch section.
    assert worker.is_alive()
    assert (bot.song_index, bot.song_name, bot.song) == (0, "One", "q")
    assert bot.restart is True
    assert bot.skip_notes == 9

    song_lock.inner.release()
    worker.join(timeout=1.0)

    assert not worker.is_alive()
    assert result == [True]
    assert (bot.song_index, bot.song_name, bot.song) == (1, "Two", "w")
    assert (bot.note_index, bot.frozen_note_index, bot.progress) == (0, 0, 0)
    assert bot.playback_start_index == 0
    assert bot.playing is True
    assert bot.freeze_note is False
    assert bot.restart is False
    assert bot.skip_notes == 0
    assert bot._force_release_all is False
    assert bot._song_generation == 7
