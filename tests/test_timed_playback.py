from __future__ import annotations

from types import SimpleNamespace

import AstraKeys
from AstraKeys import TIMED_MARKER, BotGUI, RobloxPianoBot


def test_roblox_activation_requires_a_found_and_focused_player_window(monkeypatch):
    backend = SimpleNamespace(
        find_roblox_window=lambda: None,
        activate_window=lambda _handle: True,
    )
    monkeypatch.setattr(AstraKeys, "WINDOW_BACKEND", backend)

    assert AstraKeys.activate_roblox_window() is False

    calls = []
    backend.find_roblox_window = lambda: 123
    backend.activate_window = lambda handle: calls.append(handle) or False
    assert AstraKeys.activate_roblox_window() is False
    assert calls == [123]

    backend.activate_window = lambda handle: calls.append(handle) or True
    assert AstraKeys.activate_roblox_window() is True
    assert calls == [123, 123]


def test_regular_playback_refuses_audio_only_when_no_game_output_exists(monkeypatch):
    monkeypatch.setattr(AstraKeys, "os", SimpleNamespace(name="nt"))
    focused = []
    monkeypatch.setattr(
        AstraKeys, "activate_roblox_window", lambda: focused.append(True) or True
    )

    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.song = "q w e"
    bot.is_playback = False
    bot._transport_state = SimpleNamespace(playing=False)
    bot.keyboard = None
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.audio_enabled = True
    bot.audio_player = object()
    messages = []
    bot.playback_status_callback = messages.append
    bot._gui_update = lambda: None

    assert bot.toggle_play() is False
    assert bot.playing is False
    assert focused == []
    assert messages == [AstraKeys.tr("player.output_unavailable")]


def test_midi_output_is_accepted_when_keyboard_output_is_unavailable():
    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.keyboard = None
    bot.midi_out_enabled = True
    bot.midi_service = SimpleNamespace(available=True, port=object())
    bot.audio_enabled = False
    bot.audio_player = None

    assert bot._has_playback_output() is True


def test_audio_output_is_only_accepted_for_local_preview():
    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.keyboard = None
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.audio_enabled = True
    bot.audio_player = object()

    assert bot._has_playback_output() is False
    assert bot._has_playback_output(allow_audio_preview=True) is True


def test_regular_playback_does_not_start_without_roblox_focus(monkeypatch):
    monkeypatch.setattr(AstraKeys, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(AstraKeys, "activate_roblox_window", lambda: False)

    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.song = "q w e"
    bot.is_playback = False
    bot._transport_state = SimpleNamespace(playing=False)
    bot.keyboard = object()
    messages = []
    bot.playback_status_callback = messages.append
    bot._gui_update = lambda: None

    assert bot.toggle_play() is False
    assert bot.playing is False
    assert messages == [AstraKeys.tr("player.roblox_focus_required")]


def test_start_playback_reports_roblox_focus_failure_to_status_callback(monkeypatch):
    monkeypatch.setattr(AstraKeys, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(AstraKeys, "activate_roblox_window", lambda: False)

    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.is_playback = False
    bot.playback_events = [{"time": 0.0, "key": "q", "action": "press"}]
    bot._preview_active = False
    bot.keyboard = object()
    messages = []
    bot.playback_status_callback = messages.append
    bot._gui_update = lambda: None

    assert bot.start_playback() is False
    assert messages == [AstraKeys.tr("player.roblox_focus_required")]


def test_bot_gui_status_override_survives_refresh_and_expires():
    class FakeLabel:
        def __init__(self):
            self.value = ""

        def setText(self, value):
            self.value = value

    class FakeTimer:
        def __init__(self):
            self.started = []
            self.stopped = 0

        def start(self, milliseconds):
            self.started.append(milliseconds)

        def stop(self):
            self.stopped += 1

    label = FakeLabel()
    timer = FakeTimer()
    rendered = []
    gui = SimpleNamespace(
        status_label=label,
        _status_clear_timer=timer,
        _status_override=None,
        refresh=lambda: (
            rendered.append("idle"),
            label.setText("idle"),
        ),
    )

    BotGUI.show_status_message(gui, "Open Roblox Player and try again.")
    assert label.value == "Open Roblox Player and try again."
    assert timer.started == [6000]

    # Normal state refresh should not overwrite the temporary warning.
    if gui._status_override:
        label.setText(gui._status_override)
    assert label.value == "Open Roblox Player and try again."

    BotGUI._clear_status_override(gui)
    assert gui._status_override is None
    assert label.value == "idle"
    assert rendered == ["idle"]


def test_preview_recording_returns_false_if_worker_cannot_start():
    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.is_playback = False
    bot._preview_active = False
    bot.load_recording = lambda _path: True
    bot.start_playback = lambda **_kwargs: False

    assert bot.preview_recording("recording.json", seconds=3.0) is False
    assert bot._preview_active is False


def test_start_playback_returns_false_when_the_runtime_cannot_start_worker():
    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.is_playback = False
    bot.playback_events = [{"time": 0.0, "key": "q", "action": "press"}]
    bot._preview_active = True
    bot.keyboard = object()
    bot.application_runtime = SimpleNamespace(
        start_task=lambda _name, _target: None
    )
    bot.release_all = lambda: None
    bot._gui_update = lambda: None

    assert bot.start_playback() is False
    assert bot.is_playback is False


def test_stop_transport_releases_pedal_through_the_edge_handler():
    import AstraKeys

    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot._transport_state = SimpleNamespace(
        playing=False,
        note_index=0,
        skip_notes=0,
        restart=False,
    )
    bot.playing = True
    bot.freeze_note = True
    bot.hold_star = True
    calls = []
    bot._log_play_end = lambda: calls.append(("log_end",))
    bot._set_pedal_state = lambda is_down: calls.append(("pedal", is_down))
    bot.stop_playback = lambda: calls.append(("stop_playback",))
    bot.release_all = lambda: calls.append(("release_all",))

    bot.stop_transport()

    assert calls == [
        ("log_end",),
        ("pedal", False),
        ("stop_playback",),
        ("release_all",),
    ]
    assert bot.playing is False
    assert bot.freeze_note is False


def test_timed_playback_scopes_ctrl_to_the_matching_key_press():
    class FakePlayer:
        playback_stop = False
        playback_paused = False
        playback_pause_time = 0.0
        playback_elapsed = 0.0
        playback_limit = 0
        speed = 1.0
        keyboard = None
        _preview_active = True
        _ctrl_active = False
        is_playback = True

        def __init__(self):
            self.playback_events = [
                {"time": 0.0, "key": "q", "action": "press", "ctrl": True},
                {"time": 0.0, "key": "w", "action": "press", "ctrl": False},
                {"time": 0.01, "key": "q", "action": "release", "ctrl": True},
                {"time": 0.01, "key": "w", "action": "release", "ctrl": False},
            ]
            self.pressed = []
            self.released = []

        def press_key(self, key):
            self.pressed.append((key, self._ctrl_active))

        def release_key(self, key):
            self.released.append((key, self._ctrl_active))

        def release_all(self):
            self._ctrl_active = False

        def _release_ctrl(self):
            self._ctrl_active = False

        def _gui_update(self):
            return None

    player = FakePlayer()
    RobloxPianoBot._playback_worker(player)

    assert player.pressed == [("q", True), ("w", False)]
    assert player.released == [("q", False), ("w", False)]
    assert player._ctrl_active is False



def test_timed_playback_can_start_at_a_later_event():
    class FakePlayer:
        playback_stop = False
        playback_paused = False
        playback_pause_time = 0.0
        playback_elapsed = 0.0
        playback_limit = 0
        playback_start_index = 2
        speed = 1.0
        keyboard = None
        _preview_active = True
        _ctrl_active = False
        is_playback = True

        def __init__(self):
            self.playback_events = [
                {"time": 0.0, "key": "q", "action": "press"},
                {"time": 0.1, "key": "q", "action": "release"},
                {"time": 0.2, "key": "w", "action": "press"},
                {"time": 0.3, "key": "w", "action": "release"},
            ]
            self.pressed = []
            self.released = []

        def press_key(self, key):
            self.pressed.append(key)

        def release_key(self, key):
            self.released.append(key)

        def release_all(self):
            return None

        def _release_ctrl(self):
            return None

        def _gui_update(self):
            return None

    player = FakePlayer()
    RobloxPianoBot._playback_worker(player)

    assert player.pressed == ["w"]
    assert player.released == ["w"]
    assert player.playback_start_index == 0



def test_timed_notes_f1_pauses_and_resumes_without_stopping_or_restarting():
    class FakePlayer:
        song = TIMED_MARKER + "q {100ms release}"
        is_playback = True
        playback_start_index = 2
        pause_toggles = 0
        starts = 0
        stops = 0

        def toggle_playback_pause(self):
            self.pause_toggles += 1

        def start_playback(self, start_index=0):
            self.starts += 1

        def stop_playback(self):
            self.stops += 1

    player = FakePlayer()

    RobloxPianoBot.toggle_play_smart(player)
    RobloxPianoBot.toggle_play_smart(player)

    assert player.pause_toggles == 2
    assert player.starts == 0
    assert player.stops == 0
    assert player.playback_start_index == 2

def test_timed_playback_releases_all_keys_when_a_key_press_raises():
    class FailingPlayer:
        playback_stop = False
        playback_paused = False
        playback_pause_time = 0.0
        playback_elapsed = 0.0
        playback_limit = 0
        playback_start_index = 0
        speed = 1.0
        keyboard = None
        _preview_active = True
        _ctrl_active = False
        is_playback = True

        def __init__(self):
            self.playback_events = [
                {"time": 0.0, "key": "q", "action": "press"},
            ]
            self.release_all_calls = 0

        def press_key(self, key):
            raise RuntimeError("simulated keyboard failure")

        def release_all(self):
            self.release_all_calls += 1

        def _release_ctrl(self):
            self._ctrl_active = False

        def _gui_update(self):
            return None

    player = FailingPlayer()

    RobloxPianoBot._playback_worker(player)

    assert player.release_all_calls == 1
    assert player.is_playback is False
    assert player.playback_paused is False
    assert player.playback_limit == 0
    assert player.playback_start_index == 0
    assert player._preview_active is False


def test_timed_playback_resets_ui_state_even_if_release_all_raises():
    class FailingCleanupPlayer:
        playback_stop = False
        playback_paused = False
        playback_pause_time = 0.0
        playback_elapsed = 0.0
        playback_limit = 0
        playback_start_index = 0
        speed = 1.0
        keyboard = None
        _preview_active = True
        _ctrl_active = False
        is_playback = True

        def __init__(self):
            self.playback_events = [
                {"time": 0.0, "key": "q", "action": "press"},
            ]

        def press_key(self, key):
            return None

        def release_key(self, key):
            return None

        def release_all(self):
            raise RuntimeError("simulated cleanup failure")

        def _release_ctrl(self):
            self._ctrl_active = False

        def _gui_update(self):
            return None

    player = FailingCleanupPlayer()

    RobloxPianoBot._playback_worker(player)

    assert player.is_playback is False
    assert player.playback_paused is False
    assert player.playback_limit == 0
    assert player.playback_start_index == 0
    assert player._preview_active is False


def test_timed_playback_skips_ctrl_chord_when_modifier_injection_fails():
    from astrakeys_app.playback_service import TimedPlaybackService

    class FailingKeyboard:
        def press(self, _key):
            raise OSError("simulated Ctrl scan-code failure")

        def release(self, _key):
            raise AssertionError("failed Ctrl press must not emit a key-up")

    pressed = []
    released = []
    flushes = []
    host = SimpleNamespace(
        playback_events=[
            {"time": 0.0, "key": "s", "action": "press", "ctrl": True},
            {"time": 0.1, "key": "s", "action": "release", "ctrl": True},
        ],
        auto_play_no_pedal=True,
        playback_stop=False,
        playback_paused=False,
        playback_pause_time=0.0,
        playback_start_index=0,
        playback_elapsed=0.0,
        playback_limit=0.0,
        speed=1.0,
        keyboard=FailingKeyboard(),
        keyboard_backend=SimpleNamespace(
            key=SimpleNamespace(ctrl_l="CTRL")
        ),
        is_playback=True,
        _preview_active=True,
        hold_star=False,
        freeze_note=False,
        restart=False,
        _ctrl_active=False,
        press_key=pressed.append,
        release_key=released.append,
        release_all=lambda: flushes.append("release_all"),
        _release_ctrl=lambda: None,
        _gui_update=lambda: None,
    )

    TimedPlaybackService.run(host)

    assert pressed == []
    assert released == []
    assert flushes == ["release_all"]
    assert host._ctrl_active is False
    assert host.is_playback is False


def test_timed_playback_keeps_overlapping_same_key_notes_until_last_release(
    monkeypatch,
):
    from astrakeys_app import playback_service
    from astrakeys_app.playback_service import TimedPlaybackService

    monkeypatch.setattr(
        playback_service.PrecisionWaiter,
        "wait_until",
        lambda _self, _deadline, cancel_fn=None: True,
    )
    pressed = []
    released = []
    host = SimpleNamespace(
        playback_events=[
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.1, "key": "q", "action": "press"},
            {"time": 0.2, "key": "q", "action": "release"},
            {"time": 0.3, "key": "q", "action": "release"},
        ],
        auto_play_no_pedal=True,
        playback_stop=False,
        playback_paused=False,
        playback_pause_time=0.0,
        playback_start_index=0,
        playback_elapsed=0.0,
        playback_limit=0.0,
        speed=1.0,
        keyboard=None,
        keyboard_backend=SimpleNamespace(key=SimpleNamespace(ctrl_l="CTRL")),
        is_playback=True,
        _preview_active=True,
        hold_star=False,
        freeze_note=False,
        restart=False,
        _ctrl_active=False,
        press_key=lambda key: pressed.append(key) or True,
        release_key=released.append,
        release_all=lambda: None,
        _release_ctrl=lambda: None,
        _gui_update=lambda: None,
    )

    TimedPlaybackService.run(host)

    assert pressed == ["q", "q"]
    assert released == ["q"]
    assert host.is_playback is False


def test_start_playback_refuses_to_reuse_a_worker_that_is_still_stopping():
    messages = []
    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot.is_playback = False
    bot.playback_events = [{"time": 0.0, "key": "q", "action": "press"}]
    bot.playback_thread = SimpleNamespace(is_alive=lambda: True)
    bot.playback_status_callback = messages.append
    bot._gui_update = lambda: None

    assert bot.start_playback() is False
    assert messages == [
        AstraKeys.tr("player.previous_playback_stopping")
    ]


def test_start_playback_serializes_concurrent_hotkey_and_gui_starts():
    from threading import Event, Lock, Thread

    entered = Event()
    allow_start_to_finish = Event()
    messages = []
    first_results = []
    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot._playback_start_lock = Lock()
    bot.playback_status_callback = messages.append
    bot._gui_update = lambda: None

    def blocking_start(**_kwargs):
        entered.set()
        assert allow_start_to_finish.wait(2.0)
        return True

    bot._start_playback_locked = blocking_start
    first = Thread(
        target=lambda: first_results.append(
            bot.start_playback(limit_seconds=1.0, start_index=0)
        )
    )
    first.start()
    assert entered.wait(1.0)

    # A second trigger cannot mutate playback state while the first caller
    # is between validation and worker creation.
    assert bot.start_playback() is False
    assert messages == [
        AstraKeys.tr("player.previous_playback_stopping")
    ]

    allow_start_to_finish.set()
    first.join(2.0)

    assert not first.is_alive()
    assert first_results == [True]


def test_stop_playback_waits_for_an_in_progress_start_transaction():
    from threading import Event, Lock, Thread

    start_entered = Event()
    allow_start_to_finish = Event()
    stop_started = Event()
    stop_finished = Event()
    start_results = []
    stop_results = []

    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot._playback_start_lock = Lock()
    bot.playback_status_callback = lambda _message: None
    bot._gui_update = lambda: None

    def blocking_start(**_kwargs):
        start_entered.set()
        assert allow_start_to_finish.wait(2.0)
        return True

    def stop_action():
        stop_results.append("stopped")
        stop_finished.set()
        return True

    bot._start_playback_locked = blocking_start
    bot._stop_playback_locked = stop_action

    starter = Thread(
        target=lambda: start_results.append(bot.start_playback())
    )
    starter.start()
    assert start_entered.wait(1.0)

    def invoke_stop():
        stop_started.set()
        bot.stop_playback()

    stopper = Thread(target=invoke_stop)
    stopper.start()
    assert stop_started.wait(1.0)
    assert not stop_finished.wait(0.05)

    allow_start_to_finish.set()
    starter.join(2.0)
    stopper.join(2.0)

    assert not starter.is_alive()
    assert not stopper.is_alive()
    assert start_results == [True]
    assert stop_results == ["stopped"]


def test_timed_pedal_delayed_press_is_paired_with_its_recorded_release(monkeypatch):
    from astrakeys_app import playback_service
    from astrakeys_app.playback_service import TimedPlaybackService

    monkeypatch.setattr(
        playback_service,
        "should_wait_for_timed_event",
        lambda *_args, **_kwargs: False,
    )
    delayed_calls = []
    released = []
    host = SimpleNamespace(
        playback_events=[
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.1, "key": "q", "action": "release"},
        ],
        auto_play_no_pedal=False,
        playback_stop=False,
        playback_paused=False,
        playback_pause_time=0.0,
        playback_start_index=0,
        playback_elapsed=0.0,
        playback_limit=0.0,
        speed=1.0,
        keyboard=None,
        keyboard_backend=SimpleNamespace(),
        is_playback=True,
        _preview_active=True,
        hold_star=True,
        mode=2,
        freeze_note=False,
        restart=False,
        _press_chord_with_delays=lambda *_args, **_kwargs: (
            delayed_calls.append("press") or {"q": 0.0}
        ),
        release_key=released.append,
        release_all=lambda: None,
        _release_ctrl=lambda: None,
        _gui_update=lambda: None,
    )

    TimedPlaybackService.run(host)

    assert delayed_calls == ["press"]
    assert released == ["q"]
    assert host.is_playback is False


def test_timed_pedal_restart_clears_delayed_press_refs_before_replay(monkeypatch):
    from astrakeys_app import playback_service
    from astrakeys_app.playback_service import TimedPlaybackService

    monkeypatch.setattr(
        playback_service,
        "should_wait_for_timed_event",
        lambda *_args, **_kwargs: False,
    )
    restart_checks = [0]
    delayed_calls = []
    released = []
    flushes = []

    def consume_restart():
        restart_checks[0] += 1
        return restart_checks[0] == 3

    host = SimpleNamespace(
        playback_events=[
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.1, "key": "q", "action": "release"},
        ],
        auto_play_no_pedal=False,
        playback_stop=False,
        playback_paused=False,
        playback_pause_time=0.0,
        playback_start_index=0,
        playback_elapsed=0.0,
        playback_limit=0.0,
        speed=1.0,
        keyboard=None,
        keyboard_backend=SimpleNamespace(),
        is_playback=True,
        _preview_active=True,
        hold_star=True,
        mode=2,
        freeze_note=False,
        restart=False,
        _consume_restart_request=consume_restart,
        _press_chord_with_delays=lambda *_args, **_kwargs: (
            delayed_calls.append("press") or {"q": 0.0}
        ),
        release_key=released.append,
        release_all=lambda: flushes.append("release_all"),
        _release_ctrl=lambda: None,
        _gui_update=lambda: None,
    )

    TimedPlaybackService.run(host)

    assert delayed_calls == ["press", "press"]
    assert flushes.count("release_all") == 2  # restart + final cleanup
    assert released == ["q"]
    assert host.is_playback is False


def test_timed_playback_start_is_rejected_while_trainer_owns_transport():
    from threading import Lock, RLock

    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot._transport_command_lock = RLock()
    bot._playback_start_lock = Lock()
    bot._trainer_active = True
    bot.is_playback = False
    bot.playback_events = [{"time": 0.0, "key": "q", "action": "press"}]
    messages = []
    bot.playback_status_callback = messages.append
    bot._gui_update = lambda: None

    assert bot.start_playback() is False
    assert bot.is_playback is False
    assert messages == [AstraKeys.tr("trainer.playback_active")]


def test_text_and_timed_play_commands_are_rejected_while_trainer_is_active():
    from threading import RLock

    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot._transport_command_lock = RLock()
    bot._trainer_active = True
    messages = []
    bot.playback_status_callback = messages.append
    bot._gui_update = lambda: None

    assert bot.toggle_play() is False
    assert messages == [AstraKeys.tr("trainer.playback_active")]


def test_timed_playback_start_is_blocked_when_previous_output_release_fails():
    from threading import Lock, RLock

    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot._transport_command_lock = RLock()
    bot._playback_start_lock = Lock()
    bot._trainer_active = False
    bot.is_playback = False
    bot.playback_events = [{"time": 0.0, "key": "q", "action": "press"}]
    bot.playback_thread = None
    bot.keyboard = object()
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.audio_enabled = False
    bot.audio_player = None
    bot._has_playback_output = lambda **_kwargs: True
    bot.release_all = lambda: False
    bot.playback_status_callback = lambda _message: None
    bot._gui_update = lambda: None
    bot.application_runtime = SimpleNamespace(
        start_task=lambda *_args: (_ for _ in ()).throw(
            AssertionError("worker must not start when a previous route is held")
        )
    )

    assert bot.start_playback() is False
    assert bot.is_playback is False
    assert bot._preview_active is False


def test_text_playback_start_is_blocked_when_previous_output_release_fails():
    from threading import RLock

    bot = RobloxPianoBot.__new__(RobloxPianoBot)
    AstraKeys.QtCore.QObject.__init__(bot)
    bot._transport_command_lock = RLock()
    bot._trainer_active = False
    bot.song = "q"
    bot.playing = False
    bot._has_playback_output = lambda **_kwargs: True
    bot.release_all = lambda: False
    bot.playback_status_callback = lambda _message: None
    bot._gui_update = lambda: None

    assert bot.toggle_play() is False
    assert bot.playing is False


def test_timed_playback_aborts_restart_when_old_output_routes_cannot_be_released():
    from astrakeys_app.playback_service import TimedPlaybackService

    restart_checks = [0]
    release_calls = []
    release_warnings = []
    pressed = []

    def consume_restart():
        restart_checks[0] += 1
        return restart_checks[0] == 1

    def release_all():
        release_calls.append(True)
        return False

    host = SimpleNamespace(
        playback_events=[
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.1, "key": "q", "action": "release"},
        ],
        auto_play_no_pedal=True,
        playback_stop=False,
        playback_paused=False,
        playback_pause_time=0.0,
        playback_start_index=0,
        playback_elapsed=0.0,
        playback_limit=0.0,
        speed=1.0,
        is_playback=True,
        _preview_active=False,
        _consume_restart_request=consume_restart,
        press_key=pressed.append,
        release_all=release_all,
        _report_output_release_failure=lambda: release_warnings.append(True),
        _gui_update=lambda: None,
    )

    TimedPlaybackService.run(host)

    # The pending restart must not send another note over an unconfirmed
    # previous key-up. The finalizer retries once and reports only one warning.
    assert release_calls == [True, True]
    assert release_warnings == [True]
    assert pressed == []
    assert host.playback_stop is True
    assert host.is_playback is False
    assert host._preview_active is False


def test_timed_playback_aborts_restart_when_old_output_routes_cannot_be_released():
    from astrakeys_app.playback_service import TimedPlaybackService

    restart_checks = [0]
    release_calls = []
    release_warnings = []
    pressed = []

    def consume_restart():
        restart_checks[0] += 1
        return restart_checks[0] == 1

    def release_all():
        release_calls.append(True)
        return False

    host = SimpleNamespace(
        playback_events=[
            {"time": 0.0, "key": "q", "action": "press"},
            {"time": 0.1, "key": "q", "action": "release"},
        ],
        auto_play_no_pedal=True,
        playback_stop=False,
        playback_paused=False,
        playback_pause_time=0.0,
        playback_start_index=0,
        playback_elapsed=0.0,
        playback_limit=0.0,
        speed=1.0,
        is_playback=True,
        _preview_active=False,
        _consume_restart_request=consume_restart,
        press_key=pressed.append,
        release_all=release_all,
        _report_output_release_failure=lambda: release_warnings.append(True),
        _gui_update=lambda: None,
    )

    TimedPlaybackService.run(host)

    # The pending restart must not send another note over an unconfirmed
    # previous key-up. The finalizer retries once and reports only one warning.
    assert release_calls == [True, True]
    assert release_warnings == [True]
    assert pressed == []
    assert host.playback_stop is True
    assert host.is_playback is False
    assert host._preview_active is False


def test_timed_playback_finalizer_reports_failed_output_release_once():
    from astrakeys_app.playback_service import TimedPlaybackService

    release_calls = []
    release_warnings = []
    host = SimpleNamespace(
        playback_events=[{"time": 0.0, "key": "q", "action": "press"}],
        auto_play_no_pedal=True,
        playback_stop=True,
        playback_paused=False,
        playback_pause_time=0.0,
        playback_start_index=0,
        playback_elapsed=0.0,
        playback_limit=0.0,
        speed=1.0,
        is_playback=True,
        _preview_active=False,
        release_all=lambda: release_calls.append(True) or False,
        _report_output_release_failure=lambda: release_warnings.append(True),
        _gui_update=lambda: None,
    )

    TimedPlaybackService.run(host)

    assert release_calls == [True]
    assert release_warnings == [True]
    assert host.is_playback is False

