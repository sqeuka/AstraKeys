from types import SimpleNamespace

from astrakeys_platform.windows import WindowsKeyStateBackend, WindowsWindowBackend


class FakeWin32Gui:
    def __init__(self):
        self.windows = {
            1: {"title": "Roblox", "visible": True, "minimized": False, "bounds": (0, 0, 900, 600), "class": "Game"},
            2: {"title": "Roblox Studio", "visible": True, "minimized": False, "bounds": (0, 0, 900, 600), "class": "Game"},
            3: {"title": "AstraKeys", "visible": True, "minimized": False, "bounds": (0, 0, 500, 500), "class": "Qt"},
            4: {"title": "Hidden", "visible": False, "minimized": False, "bounds": (0, 0, 100, 100), "class": "App"},
            5: {"title": "", "visible": True, "minimized": False, "bounds": (0, 0, 100, 100), "class": "App"},
            6: {"title": "Desktop", "visible": True, "minimized": False, "bounds": (0, 0, 100, 100), "class": "Progman"},
        }
        self.activated = []
        self.foreground = 0
        self.allow_focus = True

    def EnumWindows(self, callback, extra):
        for handle in self.windows:
            callback(handle, extra)

    def IsWindowVisible(self, handle):
        return self.windows[handle]["visible"]

    def IsWindow(self, handle):
        return handle in self.windows

    def IsIconic(self, handle):
        return self.windows[handle]["minimized"]

    def GetWindowText(self, handle):
        return self.windows[handle]["title"]

    def GetClassName(self, handle):
        return self.windows[handle]["class"]

    def GetWindowRect(self, handle):
        return self.windows[handle]["bounds"]

    def ShowWindow(self, handle, command):
        self.activated.append(("restore", handle, command))

    def SetForegroundWindow(self, handle):
        self.activated.append(("focus", handle))
        if self.allow_focus:
            self.foreground = handle

    def GetForegroundWindow(self):
        return self.foreground


class FakeUser32:
    def __init__(self, pressed=()):
        self.pressed = set(pressed)
        self.calls = []

    def VkKeyScanW(self, char_code):
        char = chr(char_code)
        shifted = {
            "!": (ord("1"), 0x01),
            "@": (ord("2"), 0x01),
            "#": (ord("3"), 0x01),
            "+": (0xBB, 0x01),
            ":": (0xBA, 0x01),
            "?": (0xBF, 0x01),
        }
        if char in shifted:
            virtual_key, modifiers = shifted[char]
        elif "a" <= char <= "z":
            virtual_key, modifiers = ord(char.upper()), 0
        elif "A" <= char <= "Z":
            virtual_key, modifiers = ord(char), 0x01
        else:
            virtual_key, modifiers = char_code & 0xFF, 0
        return virtual_key | (modifiers << 8)

    def VkKeyScanA(self, char_code):
        return self.VkKeyScanW(char_code)

    def GetAsyncKeyState(self, virtual_key):
        self.calls.append(virtual_key)
        return 0x8000 if virtual_key in self.pressed else 0


def test_window_backend_is_safely_unavailable_off_windows():
    backend = WindowsWindowBackend(platform_name="Linux")

    assert backend.available is False
    assert backend.list_visible_windows() == []
    assert backend.find_roblox_window() is None
    assert backend.activate_window(1) is False


def test_window_backend_lists_only_visible_named_external_windows():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    windows = backend.list_visible_windows(exclude_handles={3})

    assert windows == [("Roblox", 1), ("Roblox Studio", 2)]


def test_window_backend_finds_roblox_player_but_not_studio():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda handle: {
            1: "RobloxPlayerBeta.exe",
            2: "RobloxStudioBeta.exe",
            3: "AstraKeys.exe",
        }.get(handle),
        platform_name="Windows",
    )

    assert backend.find_roblox_window() == 1


def test_window_backend_resolves_and_reports_target_window():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.resolve_window("Roblox", preferred_handle=1) == 1
    assert backend.resolve_window("Roblox", preferred_handle=2) == 1
    state = backend.get_window_state(1)

    assert state is not None
    assert state.title == "Roblox"
    assert state.visible is True
    assert state.minimized is False
    assert state.bounds == (0, 0, 900, 600)


def test_window_backend_activates_selected_window():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.activate_window(1) is True
    assert gui.activated == [("restore", 1, 9), ("focus", 1)]
    assert gui.GetForegroundWindow() == 1


def test_physical_key_backend_is_safely_unavailable_off_windows():
    backend = WindowsKeyStateBackend(platform_name="Linux")

    assert backend.available is False
    assert backend.any_pressed({"-"}) is False


def test_physical_key_backend_maps_keys_and_detects_pressed_state():
    user32 = FakeUser32(pressed={0xBD, ord("A")})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.available
    assert backend.any_pressed({"-", "a"}) is True
    # The backend intentionally stops polling after the first pressed key.
    # Assert the complete mapping separately from the short-circuit call list.
    assert backend._cached_vk == {"-": (0xBD, 0), "a": (ord("A"), 0)}
    assert user32.calls
    assert set(user32.calls).issubset(
        {0xBD, ord("A"), 0x10, 0x11, 0x12}
    )


def test_physical_key_backend_returns_false_when_no_configured_key_is_down():
    user32 = FakeUser32()
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"-", "a", "1"}) is False



def test_physical_key_backend_requires_shift_for_shifted_pedal_symbols():
    user32 = FakeUser32(pressed={ord("1")})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"!"}) is False

    user32.pressed.add(0x10)  # VK_SHIFT
    assert backend.any_pressed({"!"}) is True


def test_physical_key_backend_maps_uppercase_pedal_key_with_shift_requirement():
    user32 = FakeUser32(pressed={ord("A")})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"A"}) is False
    user32.pressed.add(0x10)
    assert backend.any_pressed({"A"}) is True


def test_physical_key_backend_does_not_match_unshifted_letter_with_shift_held():
    user32 = FakeUser32(pressed={ord("A"), 0x10})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"a"}) is False


def test_physical_key_backend_rejects_extra_ctrl_when_shift_symbol_is_configured():
    user32 = FakeUser32(pressed={ord("1"), 0x10, 0x11})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"!"}) is False


def test_physical_key_backend_keeps_unshifted_punctuation_independent_of_shift():
    user32 = FakeUser32(pressed={0xBD})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"-"}) is True



def test_window_backend_does_not_report_success_when_windows_keeps_other_foreground():
    gui = FakeWin32Gui()
    gui.foreground = 3
    gui.allow_focus = False
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.activate_window(1) is False
    assert gui.GetForegroundWindow() == 3


def test_window_backend_prefers_real_roblox_player_process_over_browser_title():
    gui = FakeWin32Gui()
    gui.windows[7] = {
        "title": "Roblox",
        "visible": True,
        "minimized": False,
        "bounds": (0, 0, 1000, 700),
        "class": "Browser",
    }
    gui.foreground = 7
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda handle: {
            1: "RobloxPlayerBeta.exe",
            2: "RobloxStudioBeta.exe",
            3: "AstraKeys.exe",
            7: "chrome.exe",
        }.get(handle),
        platform_name="Windows",
    )

    assert backend.find_roblox_window() == 1


def test_window_backend_prefers_currently_focused_roblox_player_instance():
    gui = FakeWin32Gui()
    gui.windows[7] = {
        "title": "Roblox - Game two",
        "visible": True,
        "minimized": False,
        "bounds": (0, 0, 1000, 700),
        "class": "Game",
    }
    gui.foreground = 7
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda handle: (
            "RobloxPlayerBeta.exe" if handle in {1, 7} else None
        ),
        platform_name="Windows",
    )

    assert backend.find_roblox_window() == 7


def test_window_backend_fails_closed_when_process_identity_is_unavailable():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda _handle: None,
        platform_name="Windows",
    )

    # A browser can show a Roblox page title; title text is not proof of process.
    assert backend.find_roblox_window() is None


def test_window_backend_requires_exact_roblox_player_process_name():
    gui = FakeWin32Gui()
    gui.windows[7] = {
        "title": "Roblox",
        "visible": True,
        "minimized": False,
        "bounds": (0, 0, 1000, 700),
        "class": "Browser",
    }
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda handle: {
            1: "chrome.exe",
            7: "RobloxPlayerBeta.exe",
        }.get(handle),
        platform_name="Windows",
    )

    assert backend.find_roblox_window() == 7


def test_window_backend_reports_foreground_only_for_real_roblox_player():
    gui = FakeWin32Gui()
    gui.foreground = 1
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda handle: {
            1: "RobloxPlayerBeta.exe",
            2: "RobloxStudioBeta.exe",
            3: "AstraKeys.exe",
        }.get(handle),
        platform_name="Windows",
    )

    assert backend.is_roblox_foreground() is True

    gui.foreground = 2
    assert backend.is_roblox_foreground() is False

    gui.foreground = 3
    assert backend.is_roblox_foreground() is False


def test_window_backend_does_not_trust_a_browser_tab_named_roblox():
    gui = FakeWin32Gui()
    gui.windows[7] = {
        "title": "Roblox",
        "visible": True,
        "minimized": False,
        "bounds": (0, 0, 1000, 700),
        "class": "Browser",
    }
    gui.foreground = 7
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda _handle: "chrome.exe",
        platform_name="Windows",
    )

    assert backend.is_roblox_foreground() is False


def test_window_backend_fails_closed_when_foreground_process_cannot_be_read():
    gui = FakeWin32Gui()
    gui.foreground = 1
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda _handle: None,
        platform_name="Windows",
    )

    assert backend.is_roblox_foreground() is False


def test_window_backend_checks_cached_roblox_pid_without_reopening_process_image():
    gui = FakeWin32Gui()
    process_name_calls = []
    process_id_calls = []
    process_ids = {1: 101, 2: 202, 3: 303}
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda handle: (
            process_name_calls.append(handle)
            or {
                1: "RobloxPlayerBeta.exe",
                2: "RobloxStudioBeta.exe",
                3: "AstraKeys.exe",
            }.get(handle)
        ),
        process_id_lookup=lambda handle: (
            process_id_calls.append(handle) or process_ids.get(handle)
        ),
        platform_name="Windows",
    )
    gui.foreground = 1

    assert backend.find_roblox_window() == 1
    assert backend.is_roblox_foreground() is True
    assert backend.is_roblox_foreground() is True

    # Process image validation happens once at target discovery. Each hotkey
    # or note event only asks Windows for the foreground HWND's current PID.
    assert process_name_calls == [3, 1, 2]
    assert process_id_calls == [1, 1, 1]

    # A browser can title its window "Roblox". It must be rejected by
    # process identity without re-opening process images on the hot path.
    gui.windows[7] = {
        "title": "Roblox",
        "visible": True,
        "minimized": False,
        "bounds": (0, 0, 1000, 700),
        "class": "Browser",
    }
    process_ids[7] = 707
    gui.foreground = 7
    assert backend.is_roblox_foreground() is False
    assert process_name_calls == [3, 1, 2]
    assert process_id_calls == [1, 1, 1, 7]


def test_window_backend_rejects_replaced_foreground_process_pid():
    gui = FakeWin32Gui()
    current_pid = {1: 101}
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        process_name_lookup=lambda _handle: "RobloxPlayerBeta.exe",
        process_id_lookup=lambda handle: current_pid.get(handle),
        platform_name="Windows",
    )
    gui.foreground = 1

    assert backend.find_roblox_window() == 1
    assert backend.is_roblox_foreground() is True

    # A stale/recycled HWND is not trusted when its owning PID changes.
    current_pid[1] = 999
    assert backend.is_roblox_foreground() is False

