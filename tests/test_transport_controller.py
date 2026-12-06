from astrakeys_app.transport_controller import TransportController


class FakeTransport:
    def __init__(self):
        self.calls = []

    def toggle_play(self):
        self.calls.append(("toggle_play",))

    def stop_transport(self):
        self.calls.append(("stop",))

    def request_restart(self):
        self.calls.append(("restart",))

    def request_skip(self, delta):
        self.calls.append(("skip", delta))


def test_transport_controller_routes_common_commands_to_the_engine():
    transport = FakeTransport()
    controller = TransportController(transport)

    controller.toggle_play()
    controller.restart()
    controller.skip(25)
    controller.skip(-25)
    controller.stop()

    assert transport.calls == [
        ("toggle_play",),
        ("restart",),
        ("skip", 25),
        ("skip", -25),
        ("stop",),
    ]



def test_transport_controller_can_swap_active_engines():
    first = FakeTransport()
    second = FakeTransport()
    controller = TransportController(first)

    previous = controller.attach(second)
    controller.toggle_play()
    controller.restart()
    controller.skip(12)
    controller.stop()

    assert previous is first
    assert controller.transport is second
    assert first.calls == []
    assert second.calls == [
        ("toggle_play",),
        ("restart",),
        ("skip", 12),
        ("stop",),
    ]


def test_transport_controller_rejects_an_incomplete_engine():
    class IncompleteTransport:
        def toggle_play(self):
            return None

    try:
        TransportController(IncompleteTransport())
    except TypeError as exc:
        assert "stop_transport" in str(exc)
    else:
        raise AssertionError("an incomplete transport must be rejected")


def test_transport_controller_rejects_invalid_engine_replacements():
    controller = TransportController(FakeTransport())

    try:
        controller.attach(object())
    except TypeError as exc:
        assert "request_skip" in str(exc)
    else:
        raise AssertionError("an invalid replacement must be rejected")

    assert isinstance(controller.transport, FakeTransport)
