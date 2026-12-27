from __future__ import annotations

from threading import RLock
from types import SimpleNamespace

import AstraKeys


def _bare_bot():
    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    # RobloxPianoBot is a PyQt QObject. Initialise the native QObject base
    # before tests access Python attributes on the partially built instance.
    AstraKeys.QtCore.QObject.__init__(bot)
    return bot


def test_key_press_fails_instead_of_reporting_success_without_an_output_route():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.keyboard = None
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.audio_enabled = False
    bot.audio_player = None
    bot._ctrl_active = False
    bot.active_keys = {}
    bot._active_midi_notes = {}
    bot._active_audio_notes = set()

    assert bot._press_key_direct("q") is False
    assert bot.active_keys == {}
    assert bot._active_midi_notes == {}
    assert bot._active_audio_notes == set()


def test_audio_only_key_press_is_allowed_for_local_preview():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.keyboard = None
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.audio_enabled = True
    bot._preview_active = True
    bot._ctrl_active = False
    bot.active_keys = {}
    bot._active_midi_notes = {}
    bot._active_audio_notes = set()

    class Audio:
        def __init__(self):
            self.pressed = []

        def note_on(self, note):
            self.pressed.append(note)

    audio = Audio()
    bot.audio_player = audio

    assert bot._press_key_direct("q") is True
    assert audio.pressed
    assert bot.active_keys == {"q": True}
    assert bot._active_audio_notes == {"q"}


def test_instant_chord_presses_ctrl_group_before_plain_group():
    bot = _bare_bot()
    bot.mode = 1
    bot.keyboard = None
    bot._ctrl_active = False
    calls = []

    bot._press_chord = lambda keys: calls.append(
        ("press", tuple(keys), bot._ctrl_active)
    )
    bot._release_ctrl = lambda: setattr(bot, "_ctrl_active", False)

    bot._press_chord_groups(["a"], ["b"], pedal_bound=False)

    assert calls == [
        ("press", ("b",), True),
        ("press", ("a",), False),
    ]


def test_instant_mixed_chord_matches_trainer_modifier_group_order():
    bot = _bare_bot()
    bot.mode = 1
    bot.keyboard = None
    bot._ctrl_active = False
    calls = []

    bot._press_chord = lambda keys: calls.append(
        (tuple(keys), bot._ctrl_active)
    )
    bot._release_ctrl = lambda: setattr(bot, "_ctrl_active", False)

    # Source order starts with Shift+J, but Ctrl must be executed first.
    bot._press_chord_groups(
        ["d", "J", "G"],
        ["s"],
        pedal_bound=False,
    )

    assert calls == [
        (("s",), True),
        (("J", "G"), False),
        (("d",), False),
    ]


def test_delayed_chord_schedules_ctrl_group_before_plain_group(monkeypatch):
    bot = _bare_bot()
    bot.mode = 2
    bot.keyboard = None
    bot.min_note_delay = 0
    bot.max_note_delay = 0
    bot.hold_star = False
    bot._pedal_generation = 0
    bot._pedal_pressed_at = None
    bot._transport_state = SimpleNamespace(
        playing=True,
        restart=False,
        note_index=0,
        skip_notes=0,
    )
    bot.freeze_note = False
    bot._force_release_all = False
    bot._ctrl_active = False

    calls = []
    clock = [10.0]

    def deterministic_schedule(notes, _minimum, _maximum):
        return [(note, 0.0) for note in notes]

    monkeypatch.setattr(
        AstraKeys,
        "build_note_delay_schedule",
        deterministic_schedule,
    )
    monkeypatch.setattr(
        AstraKeys.time,
        "perf_counter",
        lambda: clock[0],
    )

    def wait_until(deadline, cancelled):
        if cancelled():
            return False
        clock[0] = max(clock[0], deadline)
        return True

    bot._wait_until = wait_until
    bot._release_ctrl = lambda: setattr(bot, "_ctrl_active", False)
    bot.press_key = lambda key: calls.append((key, bot._ctrl_active))
    bot._record_event = lambda chord, action, ctrl=False: None

    bot._press_chord_groups(
        ["a"],
        ["b"],
        pedal_bound=False,
        cancel_fn=lambda: False,
    )

    assert calls == [("b", True), ("a", False)]


def test_transpose_records_only_successfully_sent_key_presses(monkeypatch):
    bot = _bare_bot()
    bot.current_transpose = 0
    bot.keyboard_backend = SimpleNamespace(
        key=SimpleNamespace(up="UP", down="DOWN")
    )
    bot._gui_update = lambda: None

    class FailOnSecondPress:
        def __init__(self):
            self.press_count = 0
            self.releases = []

        def press(self, key):
            self.press_count += 1
            if self.press_count == 2:
                raise OSError("simulated keyboard output failure")

        def release(self, key):
            self.releases.append(key)

    keyboard = FailOnSecondPress()
    bot.keyboard = keyboard
    monkeypatch.setattr(AstraKeys.time, "sleep", lambda _seconds: None)

    bot._handle_transpose(4)

    assert bot.current_transpose == 1
    assert keyboard.releases == ["UP"]


def test_transpose_does_not_claim_success_when_keyboard_is_unavailable():
    bot = _bare_bot()
    bot.current_transpose = 2
    bot.keyboard = None
    bot._gui_update = lambda: None

    bot._handle_transpose(5)

    assert bot.current_transpose == 2



def test_delayed_mixed_chord_matches_trainer_modifier_group_order(monkeypatch):
    bot = _bare_bot()
    bot.mode = 2
    bot.keyboard = None
    bot.min_note_delay = 0
    bot.max_note_delay = 0
    bot.hold_star = False
    bot._pedal_generation = 0
    bot._pedal_pressed_at = None
    bot._transport_state = SimpleNamespace(
        playing=True,
        restart=False,
        note_index=0,
        skip_notes=0,
    )
    bot.freeze_note = False
    bot._force_release_all = False
    bot._ctrl_active = False

    calls = []
    clock = [10.0]

    def deterministic_schedule(notes, _minimum, _maximum):
        return [(note, 0.0) for note in notes]

    monkeypatch.setattr(
        AstraKeys,
        "build_note_delay_schedule",
        deterministic_schedule,
    )
    monkeypatch.setattr(AstraKeys.time, "perf_counter", lambda: clock[0])

    def wait_until(deadline, cancelled):
        if cancelled():
            return False
        clock[0] = max(clock[0], deadline)
        return True

    bot._wait_until = wait_until
    bot._release_ctrl = lambda: setattr(bot, "_ctrl_active", False)
    bot.press_key = lambda key: calls.append((key, bot._ctrl_active))
    bot._record_event = lambda chord, action, ctrl=False: None

    bot._press_chord_groups(
        ["d", "J", "G"],
        ["s"],
        pedal_bound=False,
        cancel_fn=lambda: False,
    )

    assert calls == [
        ("s", True),
        ("J", False),
        ("G", False),
        ("d", False),
    ]

def test_chord_skips_shifted_notes_when_shift_press_fails():
    bot = _bare_bot()
    bot.keyboard_backend = SimpleNamespace(key=SimpleNamespace(shift="SHIFT"))
    events = []

    class ShiftFailure:
        def press(self, key):
            events.append(("modifier_press", key))
            raise OSError("simulated SendInput failure")

        def release(self, key):
            events.append(("modifier_release", key))

    bot.keyboard = ShiftFailure()
    bot._press_key_raw = lambda key: events.append(("note_press", key))

    sent = bot._press_chord(["a", "J", "G"])
    assert sent == ("a",)

    # The unmodified key is still valid, but no black key may be sent without
    # the Shift state that gives it its intended physical piano position.
    assert events == [
        ("note_press", "a"),
        ("modifier_press", "SHIFT"),
    ]


def test_chord_releases_shift_after_sending_shifted_notes():
    bot = _bare_bot()
    bot.keyboard_backend = SimpleNamespace(key=SimpleNamespace(shift="SHIFT"))
    events = []

    class Keyboard:
        def press(self, key):
            events.append(("press", key))

        def release(self, key):
            events.append(("release", key))

    bot.keyboard = Keyboard()
    bot._press_key_raw = lambda key: events.append(("note", key))

    sent = bot._press_chord(["J", "G"])
    assert sent == ("J", "G")

    assert events == [
        ("press", "SHIFT"),
        ("note", "J"),
        ("note", "G"),
        ("release", "SHIFT"),
    ]

def test_instant_chord_skips_ctrl_group_when_ctrl_press_fails():
    bot = _bare_bot()
    bot.mode = 1
    bot.keyboard_backend = SimpleNamespace(key=SimpleNamespace(ctrl_l="CTRL"))
    bot._ctrl_active = False
    events = []

    class Keyboard:
        def press(self, key):
            events.append(("modifier_press", key))
            raise OSError("simulated SendInput failure")

        def release(self, key):
            events.append(("modifier_release", key))

    bot.keyboard = Keyboard()
    bot._press_chord = lambda keys: events.append(
        ("notes", tuple(keys), bot._ctrl_active)
    )

    pressed = bot._press_chord_groups(["a"], ["s"], pedal_bound=False)

    assert events == [
        ("modifier_press", "CTRL"),
        ("notes", ("a",), False),
    ]
    assert pressed == {"a": 0.0}


def test_delayed_chord_skips_ctrl_note_when_ctrl_press_fails(monkeypatch):
    bot = _bare_bot()
    bot.mode = 2
    bot.keyboard_backend = SimpleNamespace(key=SimpleNamespace(ctrl_l="CTRL"))
    bot.keyboard = SimpleNamespace(
        press=lambda _key: (_ for _ in ()).throw(OSError("simulated failure")),
        release=lambda _key: None,
    )
    bot.min_note_delay = 0
    bot.max_note_delay = 0
    bot.hold_star = False
    bot._pedal_generation = 0
    bot._pedal_pressed_at = None
    bot._transport_state = SimpleNamespace(
        playing=True,
        restart=False,
        note_index=0,
        skip_notes=0,
    )
    bot.freeze_note = False
    bot._force_release_all = False
    bot._ctrl_active = False
    calls = []
    clock = [10.0]

    monkeypatch.setattr(
        AstraKeys,
        "build_note_delay_schedule",
        lambda notes, _minimum, _maximum: [
            (note, 0.0) for note in notes
        ],
    )
    monkeypatch.setattr(AstraKeys.time, "perf_counter", lambda: clock[0])

    def wait_until(deadline, cancelled):
        if cancelled():
            return False
        clock[0] = max(clock[0], deadline)
        return True

    bot._wait_until = wait_until
    bot.press_key = lambda key: calls.append((key, bot._ctrl_active))
    bot._record_event = lambda *args, **kwargs: None

    delays = bot._press_chord_with_delays(
        ["a"], ["s"], pedal_bound=False, cancel_fn=lambda: False
    )

    assert calls == [("a", False)]
    # The scheduler preserves its 1 ms separation between modifier phases,
    # even when the earlier Ctrl phase is skipped after an injection failure.
    assert delays == {"a": 0.001}

def test_timed_shift_note_failure_is_not_recorded_or_released(monkeypatch):
    bot = _bare_bot()
    bot.mode = 2
    bot.keyboard_backend = SimpleNamespace(key=SimpleNamespace(shift="SHIFT"))
    keyboard_events = []

    class ShiftFailure:
        def press(self, key):
            keyboard_events.append(("press", key))
            raise OSError("simulated Shift injection failure")

        def release(self, key):
            keyboard_events.append(("release", key))

    bot.keyboard = ShiftFailure()
    bot.lock = RLock()
    bot._mistake_lock = RLock()
    bot._mistake_key_map = {}
    bot._mistake_key_ref_counts = {}
    bot._mistake_stale_releases = {}
    bot.game_mistake_percent = 0
    bot.game_mistakes_enabled = False
    bot.active_keys = {}
    bot._active_midi_notes = {}
    bot.audio_enabled = False
    bot.audio_player = None
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot._ctrl_active = False
    bot.min_note_delay = 0
    bot.max_note_delay = 0
    bot.hold_star = False
    bot._pedal_generation = 0
    bot._pedal_pressed_at = None
    bot._transport_state = SimpleNamespace(
        playing=True, restart=False, note_index=0, skip_notes=0
    )
    bot.freeze_note = False
    bot._force_release_all = False
    recorded = []
    bot._record_event = lambda chord, action, ctrl=False: recorded.append(
        (tuple(chord), action, ctrl)
    )
    monkeypatch.setattr(
        AstraKeys,
        "build_note_delay_schedule",
        lambda notes, _minimum, _maximum: [
            (note, 0.0) for note in notes
        ],
    )

    delays = bot._press_chord_with_delays(
        ["J"], [], pedal_bound=False, cancel_fn=lambda: False
    )

    assert delays == {}
    assert recorded == []
    assert keyboard_events == [("press", "SHIFT")]
    assert bot.active_keys == {}
    assert bot._active_midi_notes == {}
    assert bot._mistake_key_map == {"J": ()}

    # The matching key-up consumes the failed attempt without sending a
    # phantom release to Windows.
    bot.release_key("J")
    assert keyboard_events == [("press", "SHIFT")]


def test_single_shifted_note_failure_releases_shift_only_after_successful_down():
    bot = _bare_bot()
    bot.keyboard_backend = SimpleNamespace(key=SimpleNamespace(shift="SHIFT"))
    events = []

    class Keyboard:
        def press(self, key):
            events.append(("press", key))
            if key != "SHIFT":
                raise OSError("simulated base-key injection failure")

        def release(self, key):
            events.append(("release", key))

    bot.keyboard = Keyboard()
    bot.lock = RLock()
    bot._active_midi_notes = {}
    bot.active_keys = {}
    bot._ctrl_active = False
    bot.audio_enabled = False
    bot.audio_player = None
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)

    assert bot._press_key_direct("J") is False
    assert events == [
        ("press", "SHIFT"),
        ("press", "j"),
        ("release", "SHIFT"),
    ]
    assert bot.active_keys == {}
    assert bot._active_midi_notes == {}

def test_release_all_does_not_send_keyboard_keyups_for_midi_output_notes():
    from threading import Lock

    bot = _bare_bot()
    bot._ctrl_active = False
    bot._ctrl_pending = False
    bot.keyboard_events = []

    class Keyboard:
        def release(self, key):
            bot.keyboard_events.append(key)

    class MidiService:
        available = True
        port = object()

        def __init__(self):
            self.all_notes_off_calls = 0

        def all_notes_off(self):
            self.all_notes_off_calls += 1

    midi = MidiService()
    bot.keyboard = Keyboard()
    bot.midi_service = midi
    bot.midi_out_enabled = True
    bot.active_keys = {"q": True}
    bot._active_keyboard_keys = set()
    bot._active_midi_output_keys = {"q"}
    bot._active_midi_notes = {"q": 53}
    bot._mistake_key_map = {}
    bot._mistake_key_ref_counts = {}
    bot._mistake_stale_releases = {}
    bot._mistake_lock = RLock()
    bot._timers_lock = Lock()
    bot.pending_timers = []
    bot.audio_enabled = False
    bot.audio_player = None
    bot.lock = RLock()

    bot.release_all()

    assert midi.all_notes_off_calls == 1
    assert bot.keyboard_events == []
    assert bot.active_keys == {}
    assert bot._active_midi_output_keys == set()
    assert bot._active_keyboard_keys == set()
    assert bot._active_midi_notes == {}


def test_key_release_uses_original_backend_after_midi_setting_changes():
    bot = _bare_bot()
    midi_releases = []

    class Keyboard:
        def __init__(self):
            self.events = []

        def release(self, key):
            self.events.append(key)

    keyboard = Keyboard()
    bot.keyboard = keyboard
    bot.midi_service = SimpleNamespace(
        available=True,
        port=object(),
        note_off=midi_releases.append,
    )
    bot.midi_out_enabled = False  # Output setting was disabled after key-down.
    bot.active_keys = {"q": True}
    bot._active_keyboard_keys = set()
    bot._active_midi_output_keys = {"q"}
    bot._active_midi_notes = {"q": 53}
    bot.audio_enabled = False
    bot.audio_player = None
    bot.lock = RLock()

    bot._release_key_direct("q")

    assert midi_releases == [53]
    assert keyboard.events == []
    assert bot.active_keys["q"] is False
    assert bot._active_midi_output_keys == set()


def test_key_release_keeps_keyboard_route_after_midi_setting_changes():
    bot = _bare_bot()
    midi_releases = []

    class Keyboard:
        def __init__(self):
            self.events = []

        def release(self, key):
            self.events.append(key)

    keyboard = Keyboard()
    bot.keyboard = keyboard
    bot.midi_service = SimpleNamespace(
        available=True,
        port=object(),
        note_off=midi_releases.append,
    )
    bot.midi_out_enabled = True  # MIDI was enabled after the physical key-down.
    bot.active_keys = {"q": True}
    bot._active_keyboard_keys = {"q"}
    bot._active_midi_output_keys = set()
    bot._active_midi_notes = {"q": 53}
    bot.audio_enabled = False
    bot.audio_player = None
    bot.lock = RLock()

    bot._release_key_direct("q")

    assert keyboard.events == ["q"]
    assert midi_releases == []
    assert bot.active_keys["q"] is False
    assert bot._active_keyboard_keys == set()

def test_audio_note_off_failure_does_not_block_keyboard_or_midi_release():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.audio_enabled = True

    class BrokenAudio:
        def note_off(self, _note):
            raise OSError("simulated audio device failure")

    class Keyboard:
        def __init__(self):
            self.released = []

        def release(self, key):
            self.released.append(key)

    keyboard = Keyboard()
    midi_released = []
    bot.audio_player = BrokenAudio()
    bot.keyboard = keyboard
    bot.midi_service = SimpleNamespace(note_off=midi_released.append)
    bot.active_keys = {"q": True, "w": True}
    bot._active_keyboard_keys = {"q"}
    bot._active_midi_output_keys = {"w"}
    bot._active_midi_notes = {"q": 53, "w": 55}

    bot._release_key_direct("q")
    bot._release_key_direct("w")

    assert keyboard.released == ["q"]
    assert midi_released == [55]
    assert bot.active_keys == {"q": False, "w": False}
    assert bot._active_keyboard_keys == set()
    assert bot._active_midi_output_keys == set()
    assert bot._active_midi_notes == {}

def test_disabling_audio_monitoring_releases_active_voices():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.audio_enabled = True
    bot._active_audio_notes = {"q", "w"}
    calls = []

    class Audio:
        def all_notes_off(self):
            calls.append("all_notes_off")

    bot.audio_player = Audio()

    bot.set_audio_enabled(False)

    assert calls == ["all_notes_off"]
    assert bot.audio_enabled is False
    assert bot._active_audio_notes == set()


def test_audio_key_up_is_still_attempted_after_disable_cleanup_fails():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.audio_enabled = False
    bot._active_audio_notes = {"q"}
    bot.audio_player = None
    bot.active_keys = {"q": True}
    bot._active_keyboard_keys = {"q"}
    bot._active_midi_output_keys = set()
    bot._active_midi_notes = {"q": 53}
    releases = []

    class Audio:
        def note_off(self, note):
            releases.append(note)

    class Keyboard:
        def release(self, key):
            releases.append(key)

    bot.audio_player = Audio()
    bot.keyboard = Keyboard()

    bot._release_key_direct("q")

    assert releases == [53, "q"]
    assert bot._active_audio_notes == set()
    assert bot.active_keys["q"] is False


def test_release_all_stops_audio_voices_even_after_audio_setting_was_disabled():
    from threading import Lock

    bot = _bare_bot()
    bot._ctrl_active = False
    bot._ctrl_pending = False
    audio_calls = []

    class Audio:
        def all_notes_off(self):
            audio_calls.append("all_notes_off")

    bot.audio_player = Audio()
    bot.audio_enabled = False
    bot._active_audio_notes = {"q"}
    bot.keyboard = None
    bot._active_keyboard_keys = set()
    bot._active_midi_output_keys = set()
    bot._active_midi_notes = {"q": 53}
    bot.active_keys = {"q": True}
    bot._mistake_key_map = {}
    bot._mistake_key_ref_counts = {}
    bot._mistake_stale_releases = {}
    bot._mistake_lock = RLock()
    bot._timers_lock = Lock()
    bot.pending_timers = []
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.lock = RLock()

    bot.release_all()

    assert audio_calls == ["all_notes_off"]
    assert bot._active_audio_notes == set()
    assert bot.active_keys == {}


def _configure_midi_route_cleanup_bot(bot, midi_service, *, key="q"):
    bot.lock = RLock()
    bot.midi_service = midi_service
    bot.midi_out_enabled = False
    bot.keyboard = None
    bot.audio_player = None
    bot.audio_enabled = False
    bot._active_audio_notes = set()
    bot._active_keyboard_keys = set()
    bot._active_midi_output_keys = {key}
    bot._active_midi_notes = {key: 53}
    bot.active_keys = {key: True}


class _RouteTrackingMidiService:
    available = True

    def __init__(self):
        self.port = object()
        self.note_off_calls = []
        self.closed_ports = []

    def open_port(self, _port_name):
        previous = self.port
        self.closed_ports.append(previous)
        if getattr(self, "fail_open", False):
            self.port = None
            return False, "simulated MIDI device failure"
        self.port = object()
        return True, None

    def close_port(self):
        if self.port is not None:
            self.closed_ports.append(self.port)
        self.port = None

    def note_off(self, note):
        self.note_off_calls.append((self.port, note))


def test_closing_midi_port_clears_routes_before_a_later_key_up():
    bot = _bare_bot()
    midi = _RouteTrackingMidiService()
    _configure_midi_route_cleanup_bot(bot, midi)

    bot.close_midi_port()
    assert bot._active_midi_output_keys == set()
    assert bot.active_keys["q"] is False
    assert bot._active_midi_notes == {}

    assert bot.open_midi_port("Replacement") == (True, None)
    replacement = midi.port
    bot._release_key_direct("q")

    assert midi.note_off_calls == []
    assert replacement is midi.port
    assert bot.active_keys["q"] is False


def test_replacing_midi_port_clears_routes_owned_by_the_previous_device():
    bot = _bare_bot()
    midi = _RouteTrackingMidiService()
    _configure_midi_route_cleanup_bot(bot, midi)
    previous = midi.port

    assert bot.open_midi_port("Replacement") == (True, None)
    replacement = midi.port
    assert replacement is not previous
    assert bot._active_midi_output_keys == set()

    bot._release_key_direct("q")

    assert midi.note_off_calls == []
    assert bot.active_keys["q"] is False


def test_failed_midi_port_replacement_clears_the_closed_device_route():
    bot = _bare_bot()
    midi = _RouteTrackingMidiService()
    _configure_midi_route_cleanup_bot(bot, midi)
    midi.fail_open = True

    ok, error = bot.open_midi_port("Unavailable")

    assert ok is False
    assert error == "simulated MIDI device failure"
    assert midi.port is None
    assert bot._active_midi_output_keys == set()
    assert bot.active_keys["q"] is False
    assert bot._active_midi_notes == {}


def test_closing_midi_port_preserves_an_active_audio_route_until_key_up():
    bot = _bare_bot()
    midi = _RouteTrackingMidiService()
    _configure_midi_route_cleanup_bot(bot, midi)
    bot._active_audio_notes = {"q"}
    audio_releases = []

    class Audio:
        def note_off(self, note):
            audio_releases.append(note)

    bot.audio_player = Audio()

    bot.close_midi_port()

    assert bot._active_midi_output_keys == set()
    assert bot.active_keys["q"] is True
    assert bot._active_midi_notes == {"q": 53}

    bot._release_key_direct("q")

    assert audio_releases == [53]
    assert midi.note_off_calls == []
    assert bot._active_audio_notes == set()
    assert bot.active_keys["q"] is False
    assert bot._active_midi_notes == {}


def test_closing_midi_port_preserves_a_held_keyboard_route():
    bot = _bare_bot()
    midi = _RouteTrackingMidiService()
    _configure_midi_route_cleanup_bot(bot, midi)

    class Keyboard:
        def __init__(self):
            self.released = []

        def release(self, key):
            self.released.append(key)

    keyboard = Keyboard()
    bot.keyboard = keyboard
    bot._active_keyboard_keys = {"q"}

    bot.close_midi_port()

    assert bot._active_midi_output_keys == set()
    assert bot._active_keyboard_keys == {"q"}
    assert bot.active_keys["q"] is True

    bot._release_key_direct("q")

    assert keyboard.released == ["q"]
    assert midi.note_off_calls == []
    assert bot.active_keys["q"] is False
    assert bot._active_midi_notes == {}


def test_failed_audio_key_up_keeps_the_audio_route_active_for_cleanup():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.audio_enabled = False
    bot.audio_player = SimpleNamespace(
        note_off=lambda _note: (_ for _ in ()).throw(
            OSError("simulated audio note-off failure")
        )
    )
    bot._active_audio_notes = {"q"}
    bot._active_midi_output_keys = set()
    bot._active_keyboard_keys = set()
    bot._active_midi_notes = {"q": 53}
    bot.active_keys = {"q": True}

    bot._release_key_direct("q")

    assert bot._active_audio_notes == {"q"}
    assert bot.active_keys["q"] is True
    assert bot._active_midi_notes == {"q": 53}


def test_release_all_retains_audio_route_when_emergency_flush_fails():
    from threading import Lock

    bot = _bare_bot()
    bot._ctrl_active = False
    bot._ctrl_pending = False
    bot._mistake_lock = RLock()
    bot._mistake_key_map = {}
    bot._mistake_key_ref_counts = {}
    bot._mistake_stale_releases = {}
    bot._timers_lock = Lock()
    bot.pending_timers = []
    bot.lock = RLock()
    bot.keyboard = None
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.audio_enabled = False
    bot.audio_player = SimpleNamespace(
        all_notes_off=lambda: (_ for _ in ()).throw(
            OSError("simulated emergency audio flush failure")
        )
    )
    bot._active_audio_notes = {"q"}
    bot._active_midi_output_keys = set()
    bot._active_keyboard_keys = set()
    bot._active_midi_notes = {"q": 53}
    bot.active_keys = {"q": True}

    bot.release_all()

    assert bot._active_audio_notes == {"q"}
    assert bot.active_keys == {"q": True}
    assert bot._active_midi_notes == {"q": 53}


def test_audio_preview_does_not_report_success_when_note_on_fails():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.keyboard = None
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.audio_enabled = True
    bot._preview_active = True
    bot._ctrl_active = False
    bot.active_keys = {}
    bot._active_midi_notes = {}
    bot._active_audio_notes = set()

    class BrokenAudio:
        ok = True

        def note_on(self, _note):
            return False

    bot.audio_player = BrokenAudio()

    assert bot._press_key_direct("q") is False
    assert bot.active_keys == {}
    assert bot._active_midi_notes == {}
    assert bot._active_audio_notes == set()




def test_midi_press_failure_does_not_create_an_active_output_route():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.keyboard = None
    bot.midi_out_enabled = True
    bot.midi_service = SimpleNamespace(
        available=True,
        port=object(),
        note_on=lambda _note, velocity=100: False,
    )
    bot.audio_enabled = False
    bot.audio_player = None
    bot._ctrl_active = False
    bot.active_keys = {}
    bot._active_midi_notes = {}
    bot._active_midi_output_keys = set()
    bot._active_keyboard_keys = set()
    bot._active_audio_notes = set()

    assert bot._press_key_direct("q") is False
    assert bot.active_keys == {}
    assert bot._active_midi_output_keys == set()
    assert bot._active_midi_notes == {}


def test_midi_release_failure_keeps_the_output_route_for_retry():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.keyboard = None
    bot.midi_out_enabled = True
    bot.midi_service = SimpleNamespace(
        available=True,
        port=object(),
        note_off=lambda _note: False,
    )
    bot.audio_enabled = False
    bot.audio_player = None
    bot.active_keys = {"q": True}
    bot._active_midi_notes = {"q": 53}
    bot._active_midi_output_keys = {"q"}
    bot._active_keyboard_keys = set()
    bot._active_audio_notes = set()

    bot._release_key_direct("q")

    assert bot.active_keys == {"q": True}
    assert bot._active_midi_output_keys == {"q"}
    assert bot._active_midi_notes == {"q": 53}


def test_release_all_keeps_midi_routes_when_emergency_flush_reports_failure():
    from threading import Lock

    bot = _bare_bot()
    bot._ctrl_active = False
    bot._ctrl_pending = False
    bot._mistake_lock = RLock()
    bot._mistake_key_map = {}
    bot._mistake_key_ref_counts = {}
    bot._mistake_stale_releases = {}
    bot._timers_lock = Lock()
    bot.pending_timers = []
    bot.lock = RLock()
    bot.keyboard = None
    bot.midi_out_enabled = True
    bot.midi_service = SimpleNamespace(
        available=True,
        port=object(),
        all_notes_off=lambda: False,
        note_off=lambda _note: False,
    )
    bot.audio_enabled = False
    bot.audio_player = None
    bot._active_audio_notes = set()
    bot._active_keyboard_keys = set()
    bot._active_midi_output_keys = {"q"}
    bot._active_midi_notes = {"q": 53}
    bot.active_keys = {"q": True}

    bot.release_all()

    assert bot._active_midi_output_keys == {"q"}
    assert bot._active_midi_notes == {"q": 53}
    assert bot.active_keys == {"q": True}


def test_close_midi_port_keeps_key_routes_when_note_release_fails():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.midi_service = SimpleNamespace(
        close_port=lambda: False,
        port=object(),
    )
    bot._active_midi_output_keys = {"q"}
    bot._active_keyboard_keys = set()
    bot._active_audio_notes = set()
    bot._active_midi_notes = {"q": 53}
    bot.active_keys = {"q": True}

    assert bot.close_midi_port() is False

    assert bot._active_midi_output_keys == {"q"}
    assert bot._active_midi_notes == {"q": 53}
    assert bot.active_keys == {"q": True}


def test_close_midi_port_clears_only_routes_after_device_closed():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.midi_service = SimpleNamespace(
        close_port=lambda: True,
        port=None,
    )
    bot._active_midi_output_keys = {"q"}
    bot._active_keyboard_keys = set()
    bot._active_audio_notes = set()
    bot._active_midi_notes = {"q": 53}
    bot.active_keys = {"q": True}

    assert bot.close_midi_port() is True

    assert bot._active_midi_output_keys == set()
    assert bot._active_midi_notes == {}
    assert bot.active_keys == {"q": False}


def test_emergency_release_retries_backend_owned_modifier_keys():
    from threading import Lock

    bot = _bare_bot()
    bot._ctrl_active = False
    bot._ctrl_pending = False
    bot._mistake_lock = RLock()
    bot._mistake_key_map = {}
    bot._mistake_key_ref_counts = {}
    bot._mistake_stale_releases = {}
    bot._timers_lock = Lock()
    bot.pending_timers = []
    bot.lock = RLock()
    bot.keyboard_backend = SimpleNamespace()
    bot.keyboard = SimpleNamespace(release_all=lambda: False)
    bot.active_keys = {}
    bot._active_keyboard_keys = set()
    bot._active_midi_output_keys = set()
    bot._active_audio_notes = set()
    bot._active_midi_notes = {}
    bot.audio_player = None
    bot.audio_enabled = False
    bot.midi_out_enabled = False
    bot.midi_port = None
    bot.midi_service = SimpleNamespace(available=False, port=None)

    bot.release_all()

    # A modifier key-up failure remains owned by the platform backend and is
    # not falsely represented as a piano note or dropped from backend state.
    assert bot._active_keyboard_keys == set()
    assert bot.active_keys == {}


def test_windows_recording_preview_still_requires_roblox_focus_when_keyboard_exists(
    monkeypatch,
):
    bot = _bare_bot()
    bot.keyboard = object()
    bot.is_playback = False
    bot.playback_events = [{"time": 0.0, "key": "q", "action": "press"}]
    bot._preview_active = True
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.audio_enabled = True
    bot.audio_player = SimpleNamespace(ok=True)
    status = []
    bot.playback_status_callback = status.append
    bot._gui_update = lambda: None

    monkeypatch.setattr(AstraKeys, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(AstraKeys, "activate_roblox_window", lambda: False)

    assert bot.start_playback() is False
    assert bot.is_playback is False
    assert status == [AstraKeys.tr("player.roblox_focus_required")]


def test_windows_audio_only_recording_preview_does_not_require_roblox_focus(
    monkeypatch,
):
    bot = _bare_bot()
    bot.keyboard = None
    bot.is_playback = False
    bot.playback_events = [{"time": 0.0, "key": "q", "action": "press"}]
    bot._preview_active = True
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)
    bot.audio_enabled = True
    bot.audio_player = SimpleNamespace(ok=True)
    bot.application_runtime = SimpleNamespace(
        start_task=lambda _name, _target: object()
    )
    bot.release_all = lambda: None
    bot._gui_update = lambda: None
    bot.playback_status_callback = lambda _message: None

    def unexpected_focus_attempt():
        raise AssertionError("audio-only preview must not activate Roblox")

    monkeypatch.setattr(AstraKeys, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(
        AstraKeys, "activate_roblox_window", unexpected_focus_attempt
    )

    assert bot.start_playback() is True
    assert bot.is_playback is True


def test_pedal_up_uses_route_aware_release_without_keying_up_midi_only_notes():
    from threading import Lock

    bot = _bare_bot()
    bot._ctrl_active = False
    bot._ctrl_pending = False
    bot._mistake_lock = RLock()
    bot._mistake_key_map = {}
    bot._mistake_key_ref_counts = {}
    bot._mistake_stale_releases = {}
    bot._timers_lock = Lock()
    bot.pending_timers = []
    bot.lock = RLock()

    class Keyboard:
        def __init__(self):
            self.released = []

        def release(self, key):
            self.released.append(key)

    keyboard = Keyboard()
    midi_flushes = []
    bot.keyboard = keyboard
    bot.active_keys = {"q": True, "w": True}
    bot._active_keyboard_keys = {"w"}
    bot._active_midi_output_keys = {"q"}
    bot._active_audio_notes = set()
    bot._active_midi_notes = {"q": 53}
    bot.audio_enabled = False
    bot.audio_player = None
    bot.midi_out_enabled = True
    bot.midi_port = object()
    bot.midi_service = SimpleNamespace(
        available=True,
        port=bot.midi_port,
        all_notes_off=lambda: midi_flushes.append("all_notes_off") or True,
    )

    bot._force_release_everything()

    # q belongs only to MIDI and must never receive a physical keyboard key-up.
    # w belongs to the physical keyboard and must be released there.
    assert keyboard.released == ["w"]
    assert midi_flushes == ["all_notes_off"]
    assert bot._active_midi_output_keys == set()
    assert bot._active_keyboard_keys == set()
    assert bot._active_audio_notes == set()
    assert bot._active_midi_notes == {}
    assert bot.active_keys == {}


def test_emergency_release_preserves_mistake_source_mapping_for_failed_route_retry():
    from threading import Lock

    bot = _bare_bot()
    bot._ctrl_active = False
    bot._ctrl_pending = False
    bot._mistake_lock = RLock()
    bot._mistake_key_map = {"q": ("w",)}
    bot._mistake_key_ref_counts = {"w": 1}
    bot._mistake_stale_releases = {}
    bot._timers_lock = Lock()
    bot.pending_timers = []
    bot.lock = RLock()
    bot.keyboard = None
    bot.active_keys = {"w": True}
    bot._active_keyboard_keys = set()
    bot._active_midi_output_keys = {"w"}
    bot._active_audio_notes = set()
    bot._active_midi_notes = {"w": 53}
    bot.audio_enabled = False
    bot.audio_player = None
    bot.midi_out_enabled = True
    bot.midi_port = object()
    bot.midi_service = SimpleNamespace(
        available=True,
        port=bot.midi_port,
        all_notes_off=lambda: False,
    )
    note_off_calls = []
    bot._midi_note_off = lambda note: note_off_calls.append(note) or True

    bot._force_release_everything()

    # The route failed to flush, so the physical source still maps to the
    # actual output target. A later source key-up must retry that target.
    assert bot._active_midi_output_keys == {"w"}
    assert bot._mistake_key_map == {"q": ("w",)}
    assert bot._mistake_key_ref_counts == {"w": 1}

    bot.release_key("q")

    assert note_off_calls == [53]
    assert bot._active_midi_output_keys == set()
    assert bot._mistake_key_map == {}
    assert bot._mistake_key_ref_counts == {}
    assert bot.active_keys == {"w": False}


def test_emergency_release_swallows_late_keyup_for_already_released_mistake_target():
    from threading import Lock

    bot = _bare_bot()
    bot._ctrl_active = False
    bot._ctrl_pending = False
    bot._mistake_lock = RLock()
    bot._mistake_key_map = {"q": ("w",)}
    bot._mistake_key_ref_counts = {"w": 1}
    bot._mistake_stale_releases = {}
    bot._timers_lock = Lock()
    bot.pending_timers = []
    bot.lock = RLock()
    bot.keyboard = None
    bot.active_keys = {"w": True}
    bot._active_keyboard_keys = set()
    bot._active_midi_output_keys = {"w"}
    bot._active_audio_notes = set()
    bot._active_midi_notes = {"w": 53}
    bot.audio_enabled = False
    bot.audio_player = None
    bot.midi_out_enabled = True
    bot.midi_port = object()
    bot.midi_service = SimpleNamespace(
        available=True,
        port=bot.midi_port,
        all_notes_off=lambda: True,
    )
    note_off_calls = []
    bot._midi_note_off = lambda note: note_off_calls.append(note) or True

    bot._force_release_everything()
    bot.release_key("q")

    assert note_off_calls == []
    assert bot._active_midi_output_keys == set()
    assert bot._mistake_key_map == {}
    assert bot.active_keys == {}


def test_pedal_watchdog_monitors_timed_playback_when_text_player_is_idle():
    from threading import Event

    stop_event = Event()
    observed = []
    pedal_edges = []
    bot = _bare_bot()
    bot._transport_state = SimpleNamespace(playing=False)
    bot.is_playback = True
    bot.hold_star = True
    bot.pedal_keys = {"-"}
    bot.key_state_backend = SimpleNamespace(
        available=True,
        any_pressed=lambda keys: observed.append(tuple(keys)) or False,
    )

    def set_pedal_state(is_down):
        pedal_edges.append(is_down)
        bot.hold_star = is_down
        stop_event.set()

    bot._set_pedal_state = set_pedal_state

    bot._pedal_watchdog(stop_event)

    assert observed == [("-",)]
    assert pedal_edges == [False]
    assert bot.hold_star is False


def test_windows_focus_guard_reports_loss_once_and_resets_after_focus_returns(monkeypatch):
    bot = _bare_bot()
    focused = {"value": False}
    status = []
    bot.playback_status_callback = status.append
    bot._focus_warning_active = False
    monkeypatch.setattr(
        AstraKeys,
        "WINDOW_BACKEND",
        SimpleNamespace(is_roblox_foreground=lambda: focused["value"]),
    )

    assert bot._roblox_focus_guard() is False
    assert bot._roblox_focus_guard() is False
    assert status == [AstraKeys.tr("player.roblox_focus_required")]

    focused["value"] = True
    assert bot._roblox_focus_guard() is True
    assert bot._focus_warning_active is False

    focused["value"] = False
    assert bot._roblox_focus_guard() is False
    assert status == [
        AstraKeys.tr("player.roblox_focus_required"),
        AstraKeys.tr("player.roblox_focus_required"),
    ]


def test_windows_focus_guard_fails_closed_when_process_verifier_is_missing(monkeypatch):
    bot = _bare_bot()
    status = []
    bot.playback_status_callback = status.append
    bot._focus_warning_active = False
    monkeypatch.setattr(AstraKeys, "WINDOW_BACKEND", SimpleNamespace())

    assert bot._roblox_focus_guard() is False
    assert bot._focus_warning_active is True
    assert status == [AstraKeys.tr("player.roblox_focus_required")]


def test_audio_note_off_false_keeps_route_owned_for_retry():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.audio_enabled = True
    bot.audio_player = SimpleNamespace(note_off=lambda _note: False)
    bot._active_audio_notes = {"q"}
    bot._active_keyboard_keys = {"q"}
    bot._active_midi_output_keys = set()
    bot._active_midi_notes = {"q": 53}
    bot.active_keys = {"q": True}

    class Keyboard:
        def __init__(self):
            self.released = []

        def release(self, key):
            self.released.append(key)

    keyboard = Keyboard()
    bot.keyboard = keyboard

    bot._release_key_direct("q")

    assert keyboard.released == ["q"]
    assert bot._active_keyboard_keys == set()
    assert bot._active_audio_notes == {"q"}
    assert bot.active_keys == {"q": True}
    assert bot._active_midi_notes == {"q": 53}


def test_disable_audio_monitoring_preserves_routes_when_flush_returns_false():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.audio_enabled = True
    bot._active_audio_notes = {"q", "w"}
    bot.audio_player = SimpleNamespace(all_notes_off=lambda: False)

    bot.set_audio_enabled(False)

    assert bot.audio_enabled is False
    assert bot._active_audio_notes == {"q", "w"}


def test_release_all_returns_false_and_preserves_audio_route_when_flush_is_rejected():
    from threading import Lock

    bot = _bare_bot()
    bot._ctrl_active = False
    bot._ctrl_pending = False
    bot._mistake_lock = RLock()
    bot._mistake_key_map = {}
    bot._mistake_key_ref_counts = {}
    bot._mistake_stale_releases = {}
    bot._timers_lock = Lock()
    bot.pending_timers = []
    bot.lock = RLock()
    bot.keyboard = None
    bot.audio_enabled = False
    bot.audio_player = SimpleNamespace(all_notes_off=lambda: False)
    bot._active_audio_notes = {"q"}
    bot._active_keyboard_keys = set()
    bot._active_midi_output_keys = set()
    bot._active_midi_notes = {"q": 53}
    bot.active_keys = {"q": True}
    bot.midi_out_enabled = False
    bot.midi_service = SimpleNamespace(available=False, port=None)

    assert bot.release_all() is False
    assert bot._active_audio_notes == {"q"}
    assert bot._active_midi_notes == {"q": 53}
    assert bot.active_keys == {"q": True}


def test_rejected_audio_note_off_retains_audio_route_for_retry():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.audio_enabled = True
    bot._active_audio_notes = {"q"}
    bot._active_midi_output_keys = set()
    bot._active_keyboard_keys = {"q"}
    bot._active_midi_notes = {"q": 53}
    bot.active_keys = {"q": True}

    class RejectedAudio:
        def __init__(self):
            self.calls = []

        def note_off(self, note):
            self.calls.append(note)
            return False

    class Keyboard:
        def __init__(self):
            self.released = []

        def release(self, key):
            self.released.append(key)

    audio = RejectedAudio()
    keyboard = Keyboard()
    bot.audio_player = audio
    bot.keyboard = keyboard

    bot._release_key_direct("q")

    assert audio.calls == [53]
    assert keyboard.released == ["q"]
    assert bot._active_audio_notes == {"q"}
    assert bot._active_keyboard_keys == set()
    assert bot.active_keys == {"q": True}
    assert bot._active_midi_notes == {"q": 53}


def test_midi_press_rollback_preserves_audio_route_when_audio_note_off_fails():
    bot = _bare_bot()
    bot.lock = RLock()
    bot.keyboard = None
    bot.midi_out_enabled = True
    bot.midi_service = SimpleNamespace(available=True, port=object())
    bot.midi_port = bot.midi_service.port
    bot.midi_out_enabled = True
    bot._midi_note_on = lambda _note, velocity=100: False
    bot.audio_enabled = True
    bot.audio_player = SimpleNamespace(
        ok=True,
        note_on=lambda _note: True,
        note_off=lambda _note: False,
    )
    bot._ctrl_active = False
    bot.active_keys = {}
    bot._active_midi_notes = {}
    bot._active_midi_output_keys = set()
    bot._active_keyboard_keys = set()
    bot._active_audio_notes = set()

    assert bot._press_key_direct("q") is False
    assert bot._active_audio_notes == {"q"}
    assert bot._active_midi_notes == {"q": AstraKeys.key_to_midi("q")}
    assert bot._active_midi_output_keys == set()
    assert bot.active_keys == {}

