"""Playback startup must verify exclusive Roblox foreground focus."""


from types import SimpleNamespace


def _bot():
    return SimpleNamespace(
        keyboard=SimpleNamespace(
            requires_target_window=True,
            supports_background_target=False,
            target_available=True,
        )
    )


def test_playback_target_is_activated_and_verified(monkeypatch):
    import AstraKeys

    target = 123
    windows = SimpleNamespace(
        find_roblox_window=lambda: target,
        get_foreground_window=lambda: target,
    )
    activated = []
    monkeypatch.setattr(AstraKeys, "WINDOWS_BACKEND", windows)
    monkeypatch.setattr(
        AstraKeys,
        "activate_roblox_window",
        lambda: activated.append(target) or True,
    )

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(_bot()) is True
    assert activated == [target]


def test_playback_target_is_rejected_when_windows_does_not_grant_focus(monkeypatch):
    import AstraKeys

    target = 123
    windows = SimpleNamespace(
        find_roblox_window=lambda: target,
        get_foreground_window=lambda: 456,
    )
    monkeypatch.setattr(AstraKeys, "WINDOWS_BACKEND", windows)
    monkeypatch.setattr(AstraKeys, "activate_roblox_window", lambda: False)

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(_bot()) is False


def test_playback_target_is_rejected_when_roblox_window_is_missing(monkeypatch):
    import AstraKeys

    windows = SimpleNamespace(
        find_roblox_window=lambda: None,
        get_foreground_window=lambda: None,
    )
    monkeypatch.setattr(AstraKeys, "WINDOWS_BACKEND", windows)
    monkeypatch.setattr(AstraKeys, "activate_roblox_window", lambda: False)

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(_bot()) is False


def test_normal_keyboard_mode_does_not_require_a_roblox_window(monkeypatch):
    import AstraKeys

    monkeypatch.setattr(AstraKeys.platform, "system", lambda: "Linux")
    bot = SimpleNamespace(
        keyboard=SimpleNamespace(requires_target_window=False)
    )

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(bot) is True



def test_standard_keyboard_mode_activates_and_verifies_roblox_focus(monkeypatch):
    import AstraKeys

    target = 123
    windows = SimpleNamespace(
        find_roblox_window=lambda: target,
        get_foreground_window=lambda: target,
    )
    activated = []
    bot = SimpleNamespace(
        keyboard=SimpleNamespace(requires_target_window=False),
        _preview_active=False,
    )
    monkeypatch.setattr(AstraKeys.platform, "system", lambda: "Windows")
    monkeypatch.setattr(AstraKeys, "WINDOWS_BACKEND", windows)
    monkeypatch.setattr(
        AstraKeys,
        "activate_roblox_window",
        lambda: activated.append(target) or True,
    )

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(bot) is True
    assert activated == [target]


def test_standard_keyboard_mode_refuses_to_start_if_roblox_did_not_receive_focus(
    monkeypatch,
):
    import AstraKeys

    windows = SimpleNamespace(
        find_roblox_window=lambda: 123,
        get_foreground_window=lambda: 456,
    )
    bot = SimpleNamespace(
        keyboard=SimpleNamespace(requires_target_window=False),
        _preview_active=False,
    )
    monkeypatch.setattr(AstraKeys.platform, "system", lambda: "Windows")
    monkeypatch.setattr(AstraKeys, "WINDOWS_BACKEND", windows)
    monkeypatch.setattr(AstraKeys, "activate_roblox_window", lambda: False)

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(bot) is False


def test_playback_target_waits_for_asynchronous_foreground_change_and_binds(monkeypatch):
    import AstraKeys

    target = 123
    foreground_values = iter([456, 456, target])
    windows = SimpleNamespace(
        find_roblox_window=lambda: target,
        get_foreground_window=lambda: next(foreground_values),
    )
    bound = []
    bot = _bot()
    bot.keyboard.bind_target = lambda handle: bound.append(handle) or True
    monkeypatch.setattr(AstraKeys, "WINDOWS_BACKEND", windows)
    monkeypatch.setattr(AstraKeys, "activate_roblox_window", lambda: True)
    monkeypatch.setattr(AstraKeys.time, "sleep", lambda _seconds: None)

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(bot) is True
    assert bound == [target]


def test_playback_start_fails_when_target_binding_is_rejected(monkeypatch):
    import AstraKeys

    target = 123
    windows = SimpleNamespace(
        find_roblox_window=lambda: target,
        get_foreground_window=lambda: target,
    )
    bot = _bot()
    bot.keyboard.bind_target = lambda _handle: False
    monkeypatch.setattr(AstraKeys, "WINDOWS_BACKEND", windows)
    monkeypatch.setattr(AstraKeys, "activate_roblox_window", lambda: True)

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(bot) is False


def test_global_hotkey_uses_gui_dispatch_callback_when_installed():
    import AstraKeys

    dispatched = []
    direct = []
    bot = SimpleNamespace(
        hotkey_dispatch_callback=dispatched.append,
        _handle_hotkey_action=direct.append,
    )

    AstraKeys.RobloxPianoBot._queue_hotkey_action(bot, "toggle_play")

    assert dispatched == ["toggle_play"]
    assert direct == []


def test_global_hotkey_falls_back_to_direct_dispatch_without_gui():
    import AstraKeys

    direct = []
    bot = SimpleNamespace(
        hotkey_dispatch_callback=None,
        _handle_hotkey_action=direct.append,
    )

    AstraKeys.RobloxPianoBot._queue_hotkey_action(bot, "toggle_play")

    assert direct == ["toggle_play"]


def test_preview_does_not_steal_focus_and_binds_existing_roblox_window(monkeypatch):
    import AstraKeys

    target = 123
    windows = SimpleNamespace(
        find_roblox_window=lambda: target,
        get_foreground_window=lambda: target,
    )
    activated = []
    bound = []
    bot = _bot()
    bot._preview_active = True
    bot.keyboard.bind_target = lambda handle: bound.append(handle) or True
    monkeypatch.setattr(AstraKeys.platform, "system", lambda: "Windows")
    monkeypatch.setattr(AstraKeys, "WINDOWS_BACKEND", windows)
    monkeypatch.setattr(
        AstraKeys,
        "activate_roblox_window",
        lambda: activated.append(target) or True,
    )

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(bot) is True
    assert activated == []
    assert bound == [target]


def test_preview_is_refused_when_roblox_is_not_already_focused(monkeypatch):
    import AstraKeys

    activated = []
    windows = SimpleNamespace(
        find_roblox_window=lambda: 123,
        get_foreground_window=lambda: 456,
    )
    bot = _bot()
    bot._preview_active = True
    monkeypatch.setattr(AstraKeys.platform, "system", lambda: "Windows")
    monkeypatch.setattr(AstraKeys, "WINDOWS_BACKEND", windows)
    monkeypatch.setattr(
        AstraKeys,
        "activate_roblox_window",
        lambda: activated.append(True) or True,
    )

    assert AstraKeys.RobloxPianoBot._prepare_roblox_keyboard_target(bot) is False
    assert activated == []


def test_preview_recording_returns_false_when_transport_start_is_rejected():
    import AstraKeys

    bot = SimpleNamespace(
        is_playback=False,
        _preview_active=False,
        load_recording=lambda _filepath: True,
        start_playback=lambda **_kwargs: False,
    )

    assert AstraKeys.RobloxPianoBot.preview_recording(bot, "recording.json") is False
    assert bot._preview_active is False
