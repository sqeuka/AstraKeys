from astrakeys_platform.midi import MidiOutputService


class FakeMessage:
    def __init__(self, message_type, *, note, velocity):
        self.type = message_type
        self.note = note
        self.velocity = velocity


class FakePort:
    def __init__(self, name):
        self.name = name
        self.messages = []
        self.closed = False
        self.fail_send = False
        self.fail_close = False

    def send(self, message):
        if self.closed:
            raise RuntimeError("port is closed")
        if self.fail_send:
            raise RuntimeError("device unavailable")
        self.messages.append(message)

    def close(self):
        if self.fail_close:
            raise RuntimeError("device close failed")
        self.closed = True


class FakeMido:
    Message = FakeMessage

    def __init__(self, names=("Virtual Piano",)):
        self.names = list(names)
        self.ports = []
        self.fail_open = False

    def get_output_names(self):
        return self.names

    def open_output(self, name):
        if self.fail_open:
            raise RuntimeError("device unavailable")
        port = FakePort(name)
        self.ports.append(port)
        return port


def test_midi_service_lists_and_opens_output_ports():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)

    assert service.available
    assert service.list_ports() == ["Virtual Piano"]
    assert service.open_port("Virtual Piano") == (True, None)
    assert service.port is mido.ports[0]
    assert service.port_name == "Virtual Piano"


def test_midi_service_balances_overlapping_note_references():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)
    assert service.open_port("Virtual Piano") == (True, None)

    service.note_on(60)
    service.note_on(60)
    service.note_off(60)

    assert [(item.type, item.note) for item in service.port.messages] == [
        ("note_on", 60)
    ]

    service.note_off(60)
    assert [(item.type, item.note) for item in service.port.messages] == [
        ("note_on", 60),
        ("note_off", 60),
    ]


def test_midi_service_all_notes_off_sends_one_release_per_pitch():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)
    service.open_port("Virtual Piano")
    service.note_on(60)
    service.note_on(64)
    service.note_on(64)

    service.all_notes_off()

    assert [(item.type, item.note) for item in service.port.messages] == [
        ("note_on", 60),
        ("note_on", 64),
        ("note_off", 60),
        ("note_off", 64),
    ]


def test_midi_service_closes_previous_port_when_switching():
    mido = FakeMido(("Port A", "Port B"))
    service = MidiOutputService(mido_module=mido)
    assert service.open_port("Port A") == (True, None)
    first = service.port
    service.note_on(72)

    assert service.open_port("Port B") == (True, None)
    assert first.closed
    assert service.port is mido.ports[1]
    assert service.port_name == "Port B"
    assert first.messages[-1].type == "note_off"


def test_zero_velocity_note_on_is_treated_as_note_off():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)
    assert service.open_port("Virtual Piano") == (True, None)

    service.note_on(60)
    service.note_on(60, velocity=-1)
    assert service._note_counts == {60: 1}
    service.note_on(60, velocity=0)

    assert [(item.type, item.note, item.velocity) for item in service.port.messages] == [
        ("note_on", 60, 100),
        ("note_off", 60, 0),
    ]
    assert service._note_counts == {}


def test_midi_service_ignores_unmatched_releases_and_out_of_range_notes():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)
    assert service.open_port("Virtual Piano") == (True, None)

    service.note_off(60)
    service.note_off(-1)
    service.note_off(128)
    service.note_on(-1)
    service.note_on(128)
    service.note_on(60)

    assert [(item.type, item.note) for item in service.port.messages] == [
        ("note_on", 60)
    ]
    assert service._note_counts == {60: 1}


def test_midi_service_retries_note_release_after_a_device_send_error():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)
    assert service.open_port("Virtual Piano") == (True, None)
    service.note_on(60)
    port = service.port

    port.fail_send = True
    service.note_off(60)
    assert service._note_counts == {60: 1}

    port.fail_send = False
    service.note_off(60)
    assert service._note_counts == {}
    assert [(item.type, item.note) for item in port.messages] == [
        ("note_on", 60),
        ("note_off", 60),
    ]


def test_midi_service_retains_port_when_close_fails_and_refuses_to_switch():
    mido = FakeMido(("Port A", "Port B"))
    service = MidiOutputService(mido_module=mido)
    assert service.open_port("Port A") == (True, None)
    port = service.port
    service.note_on(72)
    port.fail_close = True

    ok, error = service.open_port("Port B")

    assert not ok
    assert "close" in error.lower()
    assert service.port is port
    assert service.port_name == "Port A"
    assert not port.closed

    port.fail_close = False
    assert service.open_port("Port B") == (True, None)
    assert port.closed
    assert service.port is mido.ports[1]


def test_midi_service_does_not_count_a_note_when_note_on_send_fails():
    mido = FakeMido()
    service = MidiOutputService(mido_module=mido)
    assert service.open_port("Virtual Piano") == (True, None)
    service.port.fail_send = True

    service.note_on(60)

    assert service._note_counts == {}
    assert service.port.messages == []


def test_midi_service_reports_missing_backend_and_open_errors():
    missing = MidiOutputService(mido_module=None)
    assert missing.available is False
    assert missing.list_ports() == []
    assert missing.open_port("Virtual Piano") == (False, "mido not installed")

    mido = FakeMido()
    mido.fail_open = True
    service = MidiOutputService(mido_module=mido)
    ok, error = service.open_port("Virtual Piano")
    assert ok is False
    assert error == "device unavailable"
    assert service.port is None
    assert service.port_name == ""
