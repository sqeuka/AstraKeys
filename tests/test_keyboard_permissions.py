from types import SimpleNamespace

from astrakeys_platform.keyboard import PynputKeyboardBackend
from astrakeys_platform.keyboard_permissions import inspect_keyboard_permissions


class FakeController:
    def press(self, _key):
        return None

    def release(self, _key):
        return None


class FakeListener:
    def __init__(self, **_callbacks):
        pass


class FakeKeyboardModule:
    Key = SimpleNamespace(shift="shift", ctrl_l="ctrl_l")
    Controller = FakeController
    Listener = FakeListener


def test_macos_reports_listener_and_output_permissions_independently():
    report = inspect_keyboard_permissions(
        system="Darwin",
        listener_available=True,
        controller_available=True,
        probes={"listen": lambda: False, "post": lambda: True},
    )

    assert report.listener_state == "permission_required"
    assert report.output_state == "ready"
    assert len(report.guidance) == 1
    assert "Input Monitoring" in report.guidance[0]


def test_macos_uses_accessibility_probe_when_post_event_probe_is_missing():
    report = inspect_keyboard_permissions(
        system="Darwin",
        listener_available=True,
        controller_available=True,
        probes={"listen": lambda: True, "accessibility": lambda: False},
    )

    assert report.listener_state == "ready"
    assert report.output_state == "permission_required"
    assert "Accessibility" in report.guidance[0]


def test_macos_reports_unknown_instead_of_guessing_when_probes_are_unavailable():
    report = inspect_keyboard_permissions(
        system="Darwin",
        listener_available=True,
        controller_available=True,
        probes={},
    )

    assert report.listener_state == "unknown"
    assert report.output_state == "unknown"
    assert report.ready is False


def test_linux_wayland_without_x11_display_is_unsupported_for_pynput():
    report = inspect_keyboard_permissions(
        system="Linux",
        listener_available=True,
        controller_available=True,
        environ={"WAYLAND_DISPLAY": "wayland-0"},
    )

    assert report.listener_state == "unsupported"
    assert report.output_state == "unsupported"
    assert any("X11 session" in item for item in report.guidance)


def test_linux_xwayland_is_reported_as_limited_not_fully_ready():
    report = inspect_keyboard_permissions(
        system="Linux",
        listener_available=True,
        controller_available=True,
        environ={"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0"},
    )

    assert report.listener_state == "limited"
    assert report.output_state == "limited"
    assert report.ready is False


def test_linux_x11_and_windows_report_ready_when_adapters_are_available():
    linux = inspect_keyboard_permissions(
        system="Linux",
        listener_available=True,
        controller_available=True,
        environ={"DISPLAY": ":0"},
    )
    windows = inspect_keyboard_permissions(
        system="Windows",
        listener_available=True,
        controller_available=True,
    )

    assert linux.listener_state == "ready"
    assert linux.output_state == "ready"
    assert windows.listener_state == "ready"
    assert windows.output_state == "ready"


def test_permission_report_is_json_safe():
    report = inspect_keyboard_permissions(
        system="Darwin",
        listener_available=True,
        controller_available=False,
        probes={"listen": lambda: True},
    )

    payload = report.as_dict()

    assert payload["platform"] == "Darwin"
    assert payload["output_state"] == "unavailable"
    assert payload["ready"] is False
    assert isinstance(payload["guidance"], list)


def test_pynput_backend_exposes_injected_permission_probes():
    backend = PynputKeyboardBackend(
        keyboard_module=FakeKeyboardModule,
        platform_name="Darwin",
        permission_probes={"listen": lambda: True, "post": lambda: True},
    )

    report = backend.permission_status()

    assert report.listener_state == "ready"
    assert report.output_state == "ready"
