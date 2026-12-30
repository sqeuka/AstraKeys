from types import SimpleNamespace
from typing import ClassVar

from astrakeys_platform.keyboard import PynputKeyboardBackend


class FakeController:
    def press(self, key):
        return None

    def release(self, key):
        return None


class FakeListener:
    instances: ClassVar[list["FakeListener"]] = []

    def __init__(self, *, on_press, on_release, **kwargs):
        self.on_press = on_press
        self.on_release = on_release
        self.win32_event_filter = kwargs.get("win32_event_filter")
        self.suppressed_events = 0
        self.joined = False
        self.stop_called = False
        self.__class__.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def join(self):
        self.joined = True

    def stop(self):
        self.stop_called = True

    def suppress_event(self):
        self.suppressed_events += 1


class FakeKeyboardModule:
    Key = SimpleNamespace(shift="shift", ctrl_l="ctrl_l")
    Controller = FakeController
    Listener = FakeListener


def test_backend_exposes_controller_and_key_enum():
    backend = PynputKeyboardBackend(keyboard_module=FakeKeyboardModule)

    assert backend.controller_available
    assert backend.listener_available
    assert backend.available
    assert isinstance(backend.controller, FakeController)
    assert backend.key.shift == "shift"


def test_backend_listener_receives_both_callbacks():
    FakeListener.instances.clear()
    backend = PynputKeyboardBackend(keyboard_module=FakeKeyboardModule)
    pressed = []
    released = []
    on_press = pressed.append
    on_release = released.append

    result = backend.listen(
        on_press=on_press,
        on_release=on_release,
    )

    assert result is True
    assert len(FakeListener.instances) == 1
    listener = FakeListener.instances[0]
    assert listener.joined
    assert listener.on_press is on_press
    assert listener.on_release is on_release


def test_backend_can_report_listener_without_controller():
    class ControllerFailure:
        def __init__(self):
            raise RuntimeError("synthetic input unavailable")

    class ListenerModule:
        Key = FakeKeyboardModule.Key
        Controller = ControllerFailure
        Listener = FakeListener

    backend = PynputKeyboardBackend(keyboard_module=ListenerModule)

    assert backend.controller_available is False
    assert backend.listener_available is True
    assert backend.available is False
    assert isinstance(backend.controller_error, RuntimeError)


def test_missing_keyboard_module_is_a_supported_degraded_state():
    backend = PynputKeyboardBackend(keyboard_module=None)

    assert backend.controller_available is False
    assert backend.listener_available is False
    assert backend.available is False
    assert backend.listen(on_press=lambda _key: None, on_release=lambda _key: None) is False


def test_listener_startup_errors_propagate():
    class BrokenListenerModule:
        Key = FakeKeyboardModule.Key
        Controller = FakeController

        @staticmethod
        def Listener(**_callbacks):
            raise PermissionError("global input permission denied")

    backend = PynputKeyboardBackend(keyboard_module=BrokenListenerModule)

    try:
        backend.listen(on_press=lambda _key: None, on_release=lambda _key: None)
    except PermissionError as exc:
        assert "permission denied" in str(exc)
    else:
        raise AssertionError("listener startup error should propagate")



def test_backend_can_stop_an_active_listener_from_another_thread():
    from threading import Event, Thread

    class BlockingListener(FakeListener):
        entered = Event()
        stopped = Event()

        def join(self):
            self.__class__.entered.set()
            self.__class__.stopped.wait(1)

        def stop(self):
            self.stop_called = True
            self.__class__.stopped.set()

    class BlockingKeyboardModule:
        Key = FakeKeyboardModule.Key
        Controller = FakeController
        Listener = BlockingListener

    BlockingListener.instances.clear()
    BlockingListener.entered.clear()
    BlockingListener.stopped.clear()
    backend = PynputKeyboardBackend(keyboard_module=BlockingKeyboardModule)
    worker = Thread(
        target=backend.listen,
        kwargs={"on_press": lambda _key: None, "on_release": lambda _key: None},
    )
    worker.start()

    assert BlockingListener.entered.wait(1)
    assert backend.stop_listening() is True
    worker.join(1)

    assert not worker.is_alive()
    assert BlockingListener.instances[0].stop_called
    assert backend.stop_listening() is False



def test_windows_listener_suppresses_only_events_selected_by_router_filter():
    FakeListener.instances.clear()
    backend = PynputKeyboardBackend(
        keyboard_module=FakeKeyboardModule,
        platform_name="Windows",
    )
    filtered = []

    assert backend.supports_selective_suppression
    backend.listen(
        on_press=lambda _key: None,
        on_release=lambda _key: None,
        win32_event_filter=lambda message, data: filtered.append((message, data)) or True,
    )

    listener = FakeListener.instances[-1]
    assert listener.win32_event_filter is not None
    result = listener.win32_event_filter(0x0100, {"vkCode": 0xBD})
    assert result is False
    assert listener.suppressed_events == 1
    assert filtered == [(0x0100, {"vkCode": 0xBD})]



def test_injected_keyboard_events_are_hidden_from_router_but_not_suppressed_system_wide():
    FakeListener.instances.clear()
    backend = PynputKeyboardBackend(
        keyboard_module=FakeKeyboardModule,
        platform_name="Windows",
    )
    backend.listen(
        on_press=lambda _key: None,
        on_release=lambda _key: None,
        win32_event_filter=lambda _message, _data: False,
    )

    listener = FakeListener.instances[-1]
    physical_pass = listener.win32_event_filter(
        0x0100, SimpleNamespace(flags=0, vkCode=0x51)
    )
    injected_pass = listener.win32_event_filter(
        0x0100, SimpleNamespace(flags=0x10, vkCode=0x51)
    )

    # True propagates a normal physical key to the listener callback.
    # False hides an injected event from the callback while leaving it in
    # the system input stream (unlike suppress_event).
    assert physical_pass is True
    assert injected_pass is False
    assert listener.suppressed_events == 0
