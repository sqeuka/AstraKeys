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
        self.messages.append(list(message))

    def close_port(self):
        self.closed = True


class FakeRtMidi:
    def __init__(self, names=("Virtual Piano",)):
        self.names = list(names)
        self.outputs = []
        self.fail_open = False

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

    service.note_on(60)
    service.note_on(60)
    service.note_off(60)

    assert service.port.messages == [[0x90, 60, 100]]

    service.note_off(60)
    assert service.port.messages == [[0x90, 60, 100], [0x80, 60, 0]]


def test_midi_service_all_notes_off_sends_one_release_per_pitch():
    rtmidi = FakeRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    service.open_port("Virtual Piano")
    service.note_on(60)
    service.note_on(64)
    service.note_on(64)

    service.all_notes_off()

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


def test_midi_note_on_requires_an_open_output_port():
    import pytest

    from astrakeys_platform.keyboard import PlaybackOutputError

    service = MidiOutputService(rtmidi_module=FakeRtMidi)

    with pytest.raises(PlaybackOutputError, match="no output port is open"):
        service.note_on(60)


def test_midi_note_on_failure_attempts_note_off_and_propagates_error():
    import pytest

    from astrakeys_platform.keyboard import PlaybackOutputError

    class PartiallyFailingPort(FakePort):
        def send_message(self, message):
            if message[0] == 0x90:
                self.messages.append(list(message))
                raise RuntimeError("device disappeared during note-on")
            super().send_message(message)

    class PartiallyFailingRtMidi(FakeRtMidi):
        def MidiOut(self):
            output = PartiallyFailingPort(self)
            self.outputs.append(output)
            return output

    rtmidi = PartiallyFailingRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)

    with pytest.raises(PlaybackOutputError, match="device disappeared during note-on"):
        service.note_on(60)

    assert service.port.messages == [
        [0x90, 60, 100],
        [0x80, 60, 0],
    ]


def test_midi_note_off_failure_preserves_note_count_for_retry():
    import pytest

    from astrakeys_platform.keyboard import PlaybackOutputError

    class FailingOnceNoteOffPort(FakePort):
        def __init__(self, owner):
            super().__init__(owner)
            self.fail_note_off_once = True

        def send_message(self, message):
            if message[0] == 0x80 and self.fail_note_off_once:
                self.fail_note_off_once = False
                raise RuntimeError("device rejected note-off")
            super().send_message(message)

    class FailingOnceRtMidi(FakeRtMidi):
        def MidiOut(self):
            output = FailingOnceNoteOffPort(self)
            self.outputs.append(output)
            return output

    rtmidi = FailingOnceRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)
    service.note_on(60)

    with pytest.raises(PlaybackOutputError, match="device rejected note-off"):
        service.note_off(60)

    assert service._note_counts == {60: 1}
    service.note_off(60)

    assert service._note_counts == {}
    assert service.port.messages == [
        [0x90, 60, 100],
        [0x80, 60, 0],
    ]


def test_midi_all_notes_off_keeps_only_failed_releases_for_retry():
    import pytest

    from astrakeys_platform.keyboard import PlaybackOutputError

    class OnePitchFailsOncePort(FakePort):
        def __init__(self, owner):
            super().__init__(owner)
            self.failed_notes = {60}

        def send_message(self, message):
            if message[0] == 0x80 and message[1] in self.failed_notes:
                self.failed_notes.remove(message[1])
                raise RuntimeError("note-off temporarily unavailable")
            super().send_message(message)

    class OnePitchFailsOnceRtMidi(FakeRtMidi):
        def MidiOut(self):
            output = OnePitchFailsOncePort(self)
            self.outputs.append(output)
            return output

    rtmidi = OnePitchFailsOnceRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)
    service.note_on(60)
    service.note_on(64)

    with pytest.raises(PlaybackOutputError, match="1 MIDI note"):
        service.all_notes_off()

    assert service._note_counts == {60: 1}
    assert service.port.messages == [
        [0x90, 60, 100],
        [0x90, 64, 100],
        [0x80, 64, 0],
    ]

    service.all_notes_off()

    assert service._note_counts == {}
    assert service.port.messages[-1] == [0x80, 60, 0]


def test_midi_note_off_reports_a_missing_output_port():
    import pytest

    from astrakeys_platform.keyboard import PlaybackOutputError

    service = MidiOutputService(rtmidi_module=FakeRtMidi())

    with pytest.raises(PlaybackOutputError, match="no output port is open"):
        service.note_off(60)


def test_partial_midi_note_on_and_failed_compensation_remain_queued_for_cleanup():
    import pytest

    from astrakeys_platform.keyboard import PlaybackOutputError

    class PartiallyFailingPort(FakePort):
        def __init__(self, owner):
            super().__init__(owner)
            self.fail_compensating_note_off_once = True

        def send_message(self, message):
            if message[0] == 0x90:
                self.messages.append(list(message))
                raise RuntimeError("device lost connection during note-on")
            if message[0] == 0x80 and self.fail_compensating_note_off_once:
                self.fail_compensating_note_off_once = False
                raise RuntimeError("device also rejected compensating note-off")
            super().send_message(message)

    class PartiallyFailingRtMidi(FakeRtMidi):
        def MidiOut(self):
            output = PartiallyFailingPort(self)
            self.outputs.append(output)
            return output

    rtmidi = PartiallyFailingRtMidi()
    service = MidiOutputService(rtmidi_module=rtmidi)
    assert service.open_port("Virtual Piano") == (True, None)

    with pytest.raises(PlaybackOutputError, match="device lost connection"):
        service.note_on(60)

    assert service._note_counts == {60: 1}
    assert service.port.messages == [[0x90, 60, 100]]

    service.all_notes_off()

    assert service._note_counts == {}
    assert service.port.messages == [
        [0x90, 60, 100],
        [0x80, 60, 0],
    ]
