from __future__ import annotations

import threading

import AstraKeys


def _bot(monkeypatch, mapping=None):
    bot = AstraKeys.RobloxPianoBot.__new__(AstraKeys.RobloxPianoBot)
    bot._mistake_key_map = {}
    bot._mistake_key_press_counts = {}
    bot._mistake_key_ref_counts = {}
    bot._mistake_stale_releases = {}
    bot._mistake_lock = threading.RLock()
    bot.game_mistakes_enabled = False
    bot.game_mistake_percent = 0
    bot.pressed = []
    bot.released = []
    bot._press_key_direct = lambda key, raw=False: bot.pressed.append(key)
    bot._release_key_direct = lambda key: bot.released.append(key)
    if mapping is not None:
        monkeypatch.setattr(
            AstraKeys,
            "choose_keyboard_mistake_keys",
            lambda key, *_args, **_kwargs: mapping.get(key, (key,)),
        )
    return bot


def test_repeated_source_press_is_released_only_after_matching_keyups():
    bot = _bot(monkeypatch=None)

    bot.press_key("q")
    bot.press_key("q")

    assert bot.pressed == ["q"]
    assert bot._mistake_key_press_counts == {"q": 2}
    assert bot._mistake_key_ref_counts == {"q": 2}

    bot.release_key("q")
    assert bot.released == []
    assert bot._mistake_key_press_counts == {"q": 1}
    assert bot._mistake_key_ref_counts == {"q": 1}

    bot.release_key("q")
    assert bot.released == ["q"]
    assert bot._mistake_key_press_counts == {}
    assert bot._mistake_key_ref_counts == {}


def test_repeated_keyup_does_not_release_another_sources_shared_mistake_target(monkeypatch):
    bot = _bot(monkeypatch, mapping={"q": ("x",), "w": ("x",)})

    bot.press_key("q")
    bot.press_key("q")
    bot.press_key("w")

    assert bot.pressed == ["x"]
    assert bot._mistake_key_ref_counts == {"x": 3}

    bot.release_key("q")
    bot.release_key("q")
    assert bot.released == []
    assert bot._mistake_key_ref_counts == {"x": 1}

    bot.release_key("w")
    assert bot.released == ["x"]
    assert bot._mistake_key_ref_counts == {}


def test_unmatched_keyup_is_ignored_when_another_source_holds_a_shared_target(monkeypatch):
    bot = _bot(monkeypatch, mapping={"q": ("x",), "w": ("x",)})

    bot.press_key("q")
    bot.release_key("w")

    assert bot.released == []
    assert bot._mistake_key_ref_counts == {"x": 1}

    bot.release_key("q")
    assert bot.released == ["x"]


def test_force_release_tracks_all_outstanding_releases_for_a_repeated_source():
    bot = _bot(monkeypatch=None)
    bot._ctrl_active = False
    bot.keyboard = None
    bot.active_keys = {}
    bot.lock = threading.RLock()
    bot.audio_enabled = False
    bot.midi_out_enabled = False
    bot.midi_port = False

    bot.press_key("q")
    bot.press_key("q")
    bot._force_release_everything()

    assert bot.released == ["q"]
    assert bot._mistake_key_map == {}
    assert bot._mistake_key_press_counts == {}
    assert bot._mistake_key_ref_counts == {}
    assert bot._mistake_stale_releases == {"q": 2}

    bot.release_key("q")
    bot.release_key("q")

    assert bot.released == ["q"]
    assert bot._mistake_stale_releases == {}
