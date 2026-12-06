from __future__ import annotations

import os
from types import SimpleNamespace

from astrakeys_platform.windowing import (
    LinuxX11WindowBackend,
    MacOSWindowBackend,
    UnavailableWindowBackend,
    create_window_backend,
)


class FakeQuartz:
    kCGWindowListOptionAll = 1
    kCGWindowListOptionOnScreenOnly = 2
    kCGNullWindowID = 0
    kCGWindowNumber = "number"
    kCGWindowLayer = "layer"
    kCGWindowName = "name"
    kCGWindowOwnerName = "owner"
    kCGWindowOwnerPID = "pid"
    kCGWindowBounds = "bounds"
    kCGWindowIsOnscreen = "onscreen"

    def __init__(self):
        self.items = [
            {"number": 101, "layer": 0, "name": "Roblox", "owner": "Roblox", "pid": 500,
             "bounds": {"X": 10, "Y": 20, "Width": 800, "Height": 600}, "onscreen": True},
            {"number": 102, "layer": 0, "name": "AstraKeys", "owner": "AstraKeys", "pid": 501,
             "bounds": {"X": 0, "Y": 0, "Width": 400, "Height": 300}, "onscreen": True},
            {"number": 103, "layer": 1, "name": "Tooltip", "owner": "Roblox", "pid": 500,
             "bounds": {"X": 0, "Y": 0, "Width": 100, "Height": 20}, "onscreen": True},
        ]

    def CGWindowListCopyWindowInfo(self, _option, _window):
        return list(self.items)


class FakeRunningApplication:
    def __init__(self):
        self.options = None

    def activateWithOptions_(self, options):
        self.options = options
        return True


class FakeAppKit:
    NSApplicationActivateIgnoringOtherApps = 2

    def __init__(self):
        self.application = FakeRunningApplication()
        self.process_id = None

    class NSRunningApplication:
        factory = None

        @classmethod
        def runningApplicationWithProcessIdentifier_(cls, process_id):
            cls.factory.process_id = process_id
            return cls.factory.application


class FakeCommandRunner:
    def __init__(self):
        self.calls = []
        self.state = "normal"

    def __call__(self, arguments, **_kwargs):
        self.calls.append(arguments)
        if arguments[1:2] == ["-lG"]:
            output = (
                "0x03800007  0  10  20  800  600 host Roblox Player\n"
                "0x03800008  0  0  0  500  400 host AstraKeys\n"
            )
            return SimpleNamespace(returncode=0, stdout=output, stderr="")
        if arguments[1:2] == ["-ia"]:
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if arguments[1:2] == ["-id"]:
            output = (
                "_NET_WM_STATE(ATOM) = _NET_WM_STATE_HIDDEN"
                if self.state == "hidden"
                else "_NET_WM_STATE(ATOM) ="
            )
            return SimpleNamespace(returncode=0, stdout=output, stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="unsupported")


def test_macos_backend_lists_resolves_tracks_and_activates_windows():
    quartz = FakeQuartz()
    appkit = FakeAppKit()
    appkit.NSRunningApplication.factory = appkit
    backend = MacOSWindowBackend(
        quartz=quartz,
        appkit=appkit,
        platform_name="Darwin",
    )

    assert backend.available is True
    assert backend.list_visible_windows(exclude_handles={102}) == [("Roblox", 101)]
    assert backend.find_roblox_window() == 101
    assert backend.resolve_window("Roblox", preferred_handle=101) == 101
    state = backend.get_window_state(101)
    assert state is not None
    assert state.bounds == (10, 20, 810, 620)
    assert state.visible is True
    assert backend.activate_window(101) is True
    assert appkit.process_id == 500
    assert appkit.application.options == 2


def test_macos_backend_excludes_own_process_even_when_native_ids_differ():
    quartz = FakeQuartz()
    quartz.items.append(
        {
            "number": 104,
            "layer": 0,
            "name": "AstraKeys Overlay",
            "owner": "AstraKeys",
            "pid": os.getpid(),
            "bounds": {"X": 0, "Y": 0, "Width": 300, "Height": 100},
            "onscreen": True,
        }
    )
    backend = MacOSWindowBackend(
        quartz=quartz,
        appkit=FakeAppKit(),
        platform_name="Darwin",
    )

    assert backend.list_visible_windows() == [("Roblox", 101), ("AstraKeys", 102)]


def test_linux_backend_uses_wmctrl_and_xprop_without_shell_execution():
    runner = FakeCommandRunner()
    backend = LinuxX11WindowBackend(
        wmctrl_path="/usr/bin/wmctrl",
        xprop_path="/usr/bin/xprop",
        env={"DISPLAY": ":0"},
        command_runner=runner,
        platform_name="Linux",
    )

    assert backend.available is True
    assert backend.list_visible_windows(exclude_handles={int("0x03800008", 16)}) == [
        ("Roblox Player", int("0x03800007", 16))
    ]
    assert backend.find_roblox_window() == int("0x03800007", 16)
    state = backend.get_window_state(int("0x03800007", 16))
    assert state is not None
    assert state.bounds == (10, 20, 810, 620)
    assert state.minimized is False
    assert backend.activate_window(int("0x03800007", 16)) is True
    assert runner.calls[-1] == ["/usr/bin/wmctrl", "-ia", "0x3800007"]


def test_linux_backend_reports_minimized_state_when_xprop_marks_hidden():
    runner = FakeCommandRunner()
    runner.state = "hidden"
    backend = LinuxX11WindowBackend(
        wmctrl_path="/usr/bin/wmctrl",
        xprop_path="/usr/bin/xprop",
        env={"DISPLAY": ":0"},
        command_runner=runner,
        platform_name="Linux",
    )

    state = backend.get_window_state(int("0x03800007", 16))

    assert state is not None
    assert state.visible is False
    assert state.minimized is True


def test_factory_degrades_safely_without_x11_or_native_dependencies():
    backend = create_window_backend(
        platform_name="Linux",
        wmctrl_path=None,
        env={"WAYLAND_DISPLAY": "wayland-0"},
        which=lambda _name: None,
    )

    assert isinstance(backend, UnavailableWindowBackend)
    assert backend.available is False


def test_factory_selects_macos_backend_when_native_modules_are_available():
    quartz = FakeQuartz()
    appkit = FakeAppKit()
    appkit.NSRunningApplication.factory = appkit

    backend = create_window_backend(
        platform_name="Darwin",
        quartz=quartz,
        appkit=appkit,
    )

    assert isinstance(backend, MacOSWindowBackend)
    assert backend.available is True
