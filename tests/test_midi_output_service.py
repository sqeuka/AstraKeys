from astrakeys_platform.midi import MidiOutputService


class FakePort:
    def __init__(self, owner):
        self.owner = owner
        self.messages = []
        self.opened_name = ""
        self.closed = False

    def get_ports(self):
        return list(self.owner.names)

    def open_port(self, index):
        if self.owner.fail_open:
            raise RuntimeError("device unavailable")
        self.opened_name = self.owner.names[index]

    def send_message(self, message):
        if self.closed:
            raise RuntimeError("port is closed")
        if self.owner.fail_send:
            raise RuntimeError("simulated MIDI send failure")
        self.messages.append(list(message))

    def close_port(self):
        self.closed = True


class FakeRtMidi:
    def __init__(self, names=("Virtual Piano",)):
        self.names = list(names)
        self.outputs = []
        self.fail_open = False
        self.fail_send = False

    def MidiOut(self):
        output = FakePort(self)
        self.outputs.append(output)
        return output


def test_midi_service_lists_and_opens_output_ports():
    rtmidi = FakeRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)

    assert service.available
    assert service.list_ports() == ["Virtual Piano"]
    assert service.open_port("Virtual Piano") == (True, None)
    assert service.port is rtmidi.outputs[-1]
    assert service.port_name == "Virtual Piano"
    assert service.port.opened_name == "Virtual Piano"


def test_midi_service_balances_overlapping_note_references():
    rtmidi = FakeRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)

    assert service.note_on(60) is True
    assert service.note_on(60) is True
    assert service.note_off(60) is True

    assert service.port.messages == [[0x90, 60, 100]]

    assert service.note_off(60) is True
    assert service.port.messages == [[0x90, 60, 100], [0x80, 60, 0]]


def test_midi_service_all_notes_off_sends_one_release_per_pitch():
    rtmidi = FakeRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    service.open_port("Virtual Piano")
    service.note_on(60)
    service.note_on(64)
    service.note_on(64)

    assert service.all_notes_off() is True

    assert service.port.messages == [
        [0x90, 60, 100],
        [0x90, 64, 100],
        [0x80, 60, 0],
        [0x80, 64, 0],
    ]


def test_midi_service_closes_previous_port_when_switching():
    rtmidi = FakeRtMidi(("Port A", "Port B"))
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Port A") == (True, None)
    first = service.port
    service.note_on(72)

    assert service.open_port("Port B") == (True, None)
    assert first.closed
    assert service.port is rtmidi.outputs[-1]
    assert service.port_name == "Port B"
    assert first.messages[-1] == [0x80, 72, 0]


def test_midi_service_reports_missing_backend_and_open_errors():
    missing = MidiOutputService(rtmidi_module=None)
    assert missing.available is False
    assert missing.list_ports() == []
    assert missing.open_port("Virtual Piano") == (False, "rtmidi not installed")

    rtmidi = FakeRtMidi()
    rtmidi.fail_open = True
    service = MidiOutputService(rtmidi_module=rtmidi)
    ok, error = service.open_port("Virtual Piano")
    assert ok is False
    assert error == "device unavailable"
    assert service.port is None
    assert service.port_name == ""


def test_midi_service_rejects_missing_port_by_name():
    rtmidi = FakeRtMidi(("Existing",))
    service = MidiOutputService(rtmidi_module=rtmidi)
    ok, error = service.open_port("Missing")

    assert ok is False
    assert error == "MIDI output port not found: Missing"



def test_midi_note_on_failure_is_reported_without_creating_a_reference():
    rtmidi = FakeRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)
    rtmidi.fail_send = True

    assert service.note_on(60) is False
    assert service._note_counts == {}

    rtmidi.fail_send = False
    assert service.note_on(60) is True
    assert service._note_counts == {60: 1}


def test_midi_note_off_failure_preserves_the_reference_for_retry():
    rtmidi = FakeRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)
    assert service.note_on(60) is True
    rtmidi.fail_send = True

    assert service.note_off(60) is False
    assert service._note_counts == {60: 1}

    rtmidi.fail_send = False
    assert service.note_off(60) is True
    assert service._note_counts == {}


def test_midi_note_off_does_not_send_for_an_untracked_pitch():
    rtmidi = FakeRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)

    assert service.note_off(61) is True
    assert service.port.messages == []


def test_midi_all_notes_off_retains_only_pitches_that_failed_to_release():
    rtmidi = FakeRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)
    assert service.note_on(60) is True
    assert service.note_on(64) is True

    class SelectiveFailurePort:
        def __init__(self, port):
            self._port = port
            self.messages = port.messages

        def send_message(self, message):
            if message[0] == 0x80 and message[1] == 64:
                raise RuntimeError("simulated note-specific release failure")
            self._port.send_message(message)

        def __getattr__(self, name):
            return getattr(self._port, name)

    service._port = SelectiveFailurePort(service.port)
    assert service.all_notes_off() is False
    assert service._note_counts == {64: 1}

    service._port = rtmidi.outputs[-1]
    assert service.all_notes_off() is True
    assert service._note_counts == {}


def test_midi_service_preserves_current_port_when_replacement_is_missing():
    rtmidi = FakeRtMidi(("Port A",))
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Port A") == (True, None)
    current_port = service.port
    assert service.note_on(72) is True

    ok, error = service.open_port("Missing")

    assert ok is False
    assert error == "MIDI output port not found: Missing"
    assert service.port is current_port
    assert service.port_name == "Port A"
    assert current_port.closed is False
    assert current_port.messages == [[0x90, 72, 100]]
    assert service._note_counts == {72: 1}


def test_midi_service_preserves_current_port_when_replacement_open_fails():
    rtmidi = FakeRtMidi(("Port A", "Port B"))
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Port A") == (True, None)
    current_port = service.port
    assert service.note_on(72) is True
    rtmidi.fail_open = True

    ok, error = service.open_port("Port B")

    assert ok is False
    assert error == "device unavailable"
    assert service.port is current_port
    assert service.port_name == "Port A"
    assert current_port.closed is False
    assert service._note_counts == {72: 1}


def test_midi_service_does_not_switch_while_old_port_cannot_release_notes():
    rtmidi = FakeRtMidi(("Port A", "Port B"))
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Port A") == (True, None)
    current_port = service.port
    assert service.note_on(72) is True
    rtmidi.fail_send = True

    ok, error = service.open_port("Port B")

    rejected_candidate = rtmidi.outputs[-1]
    assert ok is False
    assert error == "Could not release active notes from the current MIDI port"
    assert service.port is current_port
    assert service.port_name == "Port A"
    assert current_port.closed is False
    assert current_port.messages == [[0x90, 72, 100]]
    assert service._note_counts == {72: 1}
    assert rejected_candidate.closed is True

    rtmidi.fail_send = False
    assert service.open_port("Port B") == (True, None)
    assert current_port.closed is True
    assert current_port.messages[-1] == [0x80, 72, 0]
    assert service.port is rtmidi.outputs[-1]
    assert service.port_name == "Port B"
    assert service._note_counts == {}


def test_midi_service_close_port_keeps_failed_note_releases_for_retry():
    rtmidi = FakeRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)
    current_port = service.port
    assert service.note_on(60) is True
    rtmidi.fail_send = True

    assert service.close_port() is False
    assert service.port is current_port
    assert service.port_name == "Virtual Piano"
    assert current_port.closed is False
    assert service._note_counts == {60: 1}

    rtmidi.fail_send = False
    assert service.close_port() is True
    assert current_port.closed is True
    assert service.port is None
    assert service.port_name == ""
    assert service._note_counts == {}

