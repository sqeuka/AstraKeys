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
        self.posted = []
        self.foreground_result = True
        self.foreground_handle = 1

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
        if self.foreground_result:
            self.foreground_handle = handle
        return self.foreground_result

    def GetForegroundWindow(self):
        return self.foreground_handle

    def PostMessage(self, handle, message, wparam, lparam):
        self.posted.append((handle, message, wparam, lparam))


class FakeUser32:
    def __init__(self, pressed=()):
        self.pressed = set(pressed)
        self.calls = []

    def VkKeyScanA(self, char_code):
        return {
            ord("!"): 0x0131,
            ord("é"): -1,
            ord("ö"): 0xFFFF,
        }.get(char_code, char_code & 0xFF)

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
    assert backend._cached_vk == {
        "-": (0xBD, 0),
        "a": (ord("A"), 0),
    }
    assert user32.calls
    assert set(user32.calls).issubset(
        {0xBD, ord("A"), backend._VK_SHIFT, backend._VK_CONTROL, backend._VK_MENU}
    )



def test_physical_pedal_poll_ignores_keyboard_modifiers():
    user32 = FakeUser32(pressed={0xBD, 0x10})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    # Character matching distinguishes '-' from shifted '_'.
    assert backend.any_pressed({"-"}) is False
    # The pedal watchdog matches the physical key regardless of Shift.
    assert backend.any_physical_pressed({"-"}) is True

    shifted_symbol = FakeUser32(pressed={ord("1")})
    symbol_backend = WindowsKeyStateBackend(
        user32=shifted_symbol, platform_name="Windows"
    )
    assert symbol_backend.any_physical_pressed({"!"}) is True


def test_physical_key_backend_returns_false_when_no_configured_key_is_down():
    user32 = FakeUser32()
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"-", "a", "1"}) is False

def test_physical_key_backend_requires_shift_for_symbols():
    unshifted = FakeUser32(pressed={ord("1")})
    backend = WindowsKeyStateBackend(user32=unshifted, platform_name="Windows")

    assert backend.any_pressed({"!"}) is False
    assert backend._cached_vk == {"!": (ord("1"), backend._MOD_SHIFT)}

    shifted = FakeUser32(pressed={ord("1"), backend._VK_SHIFT})
    shifted_backend = WindowsKeyStateBackend(
        user32=shifted, platform_name="Windows"
    )

    assert shifted_backend.any_pressed({"!"}) is True
    assert shifted_backend.any_pressed({"1"}) is False


def test_physical_key_backend_distinguishes_uppercase_letters_from_lowercase():
    letter_only = FakeUser32(pressed={ord("Q")})
    uppercase_backend = WindowsKeyStateBackend(
        user32=letter_only, platform_name="Windows"
    )

    assert uppercase_backend.any_pressed({"Q"}) is False

    shifted_letter = FakeUser32(pressed={ord("Q"), 0x10})
    shifted_backend = WindowsKeyStateBackend(
        user32=shifted_letter, platform_name="Windows"
    )

    assert shifted_backend.any_pressed({"Q"}) is True
    assert shifted_backend.any_pressed({"q"}) is False

    lowercase_backend = WindowsKeyStateBackend(
        user32=letter_only, platform_name="Windows"
    )
    assert lowercase_backend.any_pressed({"q"}) is True


def test_physical_key_backend_uses_vk_scan_modifier_flags_for_fallback_keys():
    user32 = FakeUser32(pressed={ord("e"), 0x10})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"é"}) is False
    # Unknown/unmappable characters must not fall through to a false VK 0xFF.
    assert backend._virtual_key("é") is None
    assert backend._virtual_key("ö") is None


def test_physical_key_backend_requires_control_and_alt_when_vk_scan_requests_them():
    class ModifierUser32(FakeUser32):
        def VkKeyScanA(self, char_code):
            return 0x0645 if char_code == ord("é") else super().VkKeyScanA(char_code)

    without_modifiers = ModifierUser32(pressed={ord("E")})
    backend = WindowsKeyStateBackend(
        user32=without_modifiers, platform_name="Windows"
    )
    assert backend.any_pressed({"é"}) is False

    with_only_control = ModifierUser32(pressed={ord("E"), 0x11})
    backend = WindowsKeyStateBackend(
        user32=with_only_control, platform_name="Windows"
    )
    assert backend.any_pressed({"é"}) is False

    with_both = ModifierUser32(pressed={ord("E"), 0x11, 0x12})
    backend = WindowsKeyStateBackend(user32=with_both, platform_name="Windows")
    assert backend.any_pressed({"é"}) is True

def test_physical_key_backend_does_not_match_unshifted_key_when_shift_is_down():
    user32 = FakeUser32(pressed={0xBD, 0x10})
    backend = WindowsKeyStateBackend(user32=user32, platform_name="Windows")

    assert backend.any_pressed({"-"}) is False
    assert backend.any_pressed({"_"}) is True

def test_window_backend_reports_foreground_activation_denied():
    gui = FakeWin32Gui()
    gui.foreground_result = False
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.activate_window(1) is False


class FakeNativeFunction:
    def __init__(self, callback):
        self.callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self.callback(*args)


class FakeDwmApi:
    def __init__(self, results):
        self.results = list(results)
        self.attributes = []
        self.DwmSetWindowAttribute = FakeNativeFunction(self._set_attribute)

    def _set_attribute(self, handle, attribute, value, size):
        self.attributes.append((handle.value, attribute, size))
        return self.results.pop(0)


def test_window_backend_reports_caption_color_success_only_for_successful_hresult(
    monkeypatch,
):
    import ctypes

    api = FakeDwmApi([0, 0, 0])
    monkeypatch.setattr(ctypes, "WinDLL", lambda _name: api, raising=False)
    backend = WindowsWindowBackend(
        win32gui=FakeWin32Gui(),
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.set_caption_colors(
        123,
        background=(10, 20, 30),
        text=(40, 50, 60),
        border=(70, 80, 90),
    ) is True
    assert [item[1] for item in api.attributes] == [35, 36, 34]
    assert all(item[0] == 123 for item in api.attributes)


def test_window_backend_reports_dwm_hresult_failure(monkeypatch):
    import ctypes

    api = FakeDwmApi([0, -2147024809, 0])
    monkeypatch.setattr(ctypes, "WinDLL", lambda _name: api, raising=False)
    backend = WindowsWindowBackend(
        win32gui=FakeWin32Gui(),
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.set_caption_colors(
        123,
        background=(10, 20, 30),
        text=(40, 50, 60),
        border=(70, 80, 90),
    ) is False
    assert [item[1] for item in api.attributes] == [35, 36]




def test_window_backend_posts_message_to_explicit_handle_without_activation():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.post_message(1, 0x0100, 0x41, 1) is True
    assert gui.posted == [(1, 0x0100, 0x41, 1)]
    assert gui.activated == []


def test_window_backend_rejects_invalid_handle_and_postmessage_errors():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.post_message(999, 0x0100, 0x41, 1) is False
    assert gui.posted == []

    def fail_post(*_args):
        raise OSError("window unavailable")

    gui.PostMessage = fail_post
    assert backend.post_message(1, 0x0100, 0x41, 1) is False
    assert gui.activated == []



def test_window_backend_reports_current_foreground_handle():
    gui = FakeWin32Gui()
    backend = WindowsWindowBackend(
        win32gui=gui,
        win32con=SimpleNamespace(SW_RESTORE=9),
        platform_name="Windows",
    )

    assert backend.get_foreground_window() == 1
    gui.foreground_handle = 2
    assert backend.get_foreground_window() == 2
