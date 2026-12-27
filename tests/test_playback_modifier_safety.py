from __future__ import annotations

from types import SimpleNamespace

import AstraKeys


def _bare_bot():
    return AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)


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

