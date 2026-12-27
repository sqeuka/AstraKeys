"""MIDI output device service using python-rtmidi directly."""

import logging
import threading
from typing import Any

_DEFAULT = object()
logger = logging.getLogger("AstraKeys.midi")


class MidiOutputService:
    """Owns the RtMidi output port and balances overlapping note events."""

    def __init__(self, *, rtmidi_module: Any = _DEFAULT):
        if rtmidi_module is _DEFAULT:
            try:
                import rtmidi as rtmidi_module
            except Exception:  # noqa: BLE001 - MIDI output is optional
                rtmidi_module = None
        self._rtmidi = rtmidi_module
        self._port = None
        self._port_name = ""
        self._note_counts: dict[int, int] = {}
        self._lock = threading.RLock()

    @property
    def available(self) -> bool:
        return self._rtmidi is not None

    @property
    def port(self):
        return self._port

    @property
    def port_name(self) -> str:
        return self._port_name

    @port_name.setter
    def port_name(self, value: str) -> None:
        self._port_name = str(value or "").strip()

    def list_ports(self) -> list[str]:
        if not self.available:
            return []
        try:
            output = self._rtmidi.MidiOut()
            return list(output.get_ports())
        except Exception as exc:  # noqa: BLE001 - backend errors differ by MIDI driver
            logger.debug("Could not enumerate MIDI output devices: %s", exc)
            return []

    def open_port(self, port_name: str) -> tuple[bool, str | None]:
        if not self.available:
            return False, "rtmidi not installed"
        normalized_name = str(port_name or "").strip()
        if not normalized_name:
            return False, "MIDI output port name is empty"

        output = None
        with self._lock:
            if self._port is not None and self._port_name == normalized_name:
                return True, None

            # Prepare the replacement before disturbing the current route. A
            # misspelled, disconnected or busy target must not kill working MIDI.
            try:
                output = self._rtmidi.MidiOut()
                names = list(output.get_ports())
                try:
                    port_index = names.index(normalized_name)
                except ValueError as exc:
                    raise ValueError(
                        f"MIDI output port not found: {normalized_name}"
                    ) from exc
                output.open_port(port_index)
            except Exception as exc:  # noqa: BLE001 - MIDI drivers expose varied errors
                logger.warning(
                    "Could not prepare MIDI output %r: %s", normalized_name, exc
                )
                if output is not None:
                    try:
                        output.close_port()
                    except Exception:
                        logger.debug(
                            "Could not close partially opened MIDI candidate",
                            exc_info=True,
                        )
                return False, str(exc)

            # Do not discard the old device or its note references until every
            # outstanding note-off has been accepted and the port is closed.
            if not self._close_locked():
                try:
                    output.close_port()
                except Exception:
                    logger.debug(
                        "Could not close rejected MIDI candidate", exc_info=True
                    )
                return (
                    False,
                    "Could not release active notes from the current MIDI port",
                )

            self._port = output
            self._port_name = normalized_name
        return True, None

    def _send_note_off_locked(self, note: int) -> bool:
        if self._port is None:
            return False
        try:
            self._port.send_message([0x80, int(note), 0])
        except Exception as exc:  # noqa: BLE001 - device can disappear during release
            logger.debug("Could not release MIDI note %s: %s", note, exc)
            return False
        return True

    def _close_locked(self) -> bool:
        """Close the current port only after all owned notes are released."""
        if self._port is None:
            return not self._note_counts

        released_all = True
        for note in tuple(self._note_counts):
            if self._send_note_off_locked(note):
                self._note_counts.pop(note, None)
            else:
                released_all = False

        if not released_all:
            logger.warning(
                "Keeping MIDI output %r open because note-offs failed: %s",
                self._port_name,
                sorted(self._note_counts),
            )
            return False

        try:
            self._port.close_port()
        except Exception as exc:  # noqa: BLE001 - device can disappear during close
            logger.debug("Could not close MIDI output port: %s", exc)
            return False

        self._port = None
        self._port_name = ""
        return True

    def close_port(self) -> bool:
        with self._lock:
            return self._close_locked()

    def note_on(self, note: int | None, velocity: int = 100) -> bool:
        if note is None:
            return False
        try:
            note_number = int(note)
            velocity_number = int(velocity)
        except (TypeError, ValueError, OverflowError):
            return False
        if not 0 <= note_number <= 127:
            return False
        velocity_number = max(1, min(127, velocity_number))
        with self._lock:
            if self._port is None:
                return False
            count = self._note_counts.get(note_number, 0)
            if count == 0:
                try:
                    self._port.send_message([0x90, note_number, velocity_number])
                except Exception as exc:  # noqa: BLE001 - device can disappear during playback
                    logger.debug("Could not send MIDI note %s: %s", note_number, exc)
                    return False
            self._note_counts[note_number] = count + 1
            return True

    def note_off(self, note: int | None) -> bool:
        if note is None:
            return False
        try:
            note_number = int(note)
        except (TypeError, ValueError, OverflowError):
            return False
        if not 0 <= note_number <= 127:
            return False
        with self._lock:
            count = self._note_counts.get(note_number, 0)
            if count <= 0:
                # Never send an unsolicited note-off for a pitch we do not own.
                return True
            if self._port is None:
                return False
            if count > 1:
                self._note_counts[note_number] = count - 1
                return True
            if not self._send_note_off_locked(note_number):
                return False
            self._note_counts.pop(note_number, None)
            return True

    def all_notes_off(self) -> bool:
        with self._lock:
            if self._port is None:
                return not self._note_counts
            succeeded = True
            for note in tuple(self._note_counts):
                if self._send_note_off_locked(note):
                    self._note_counts.pop(note, None)
                else:
                    succeeded = False
            return succeeded
