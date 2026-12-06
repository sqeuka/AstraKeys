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
