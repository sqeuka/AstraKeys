"""MIDI output device service using python-rtmidi directly."""

import logging
import threading
from typing import Any

from .keyboard import PlaybackOutputError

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
        try:
            with self._lock:
                self._close_locked()
                output = self._rtmidi.MidiOut()
                names = list(output.get_ports())
                try:
                    port_index = names.index(normalized_name)
                except ValueError as exc:
                    raise ValueError(f"MIDI output port not found: {normalized_name}") from exc
                output.open_port(port_index)
                self._port = output
                self._port_name = normalized_name
            return True, None
        except Exception as exc:  # noqa: BLE001 - backend errors differ by MIDI driver
            logger.warning("Could not open MIDI output %r: %s", normalized_name, exc)
            if output is not None:
                try:
                    output.close_port()
                except Exception:
                    logger.debug("Could not close partially opened MIDI port", exc_info=True)
            with self._lock:
                self._port = None
                self._port_name = ""
                self._note_counts.clear()
            return False, str(exc)

    def _send_note_off_locked(self, note: int) -> None:
        if self._port is None:
            return
        try:
            self._port.send_message([0x80, int(note), 0])
        except Exception as exc:
            raise PlaybackOutputError(
                f"Could not release MIDI note {note}: {exc}"
            ) from exc

    def _close_locked(self) -> None:
        if self._port is not None:
            for note in tuple(self._note_counts):
                try:
                    self._send_note_off_locked(note)
                except PlaybackOutputError:
                    # Port replacement/close is final cleanup. We cannot retry
                    # after closing this device, but must still close it.
                    logger.exception(
                        "Could not release MIDI note %s while closing port", note
                    )
            try:
                self._port.close_port()
            except Exception as exc:  # noqa: BLE001 - device can disappear during close
                logger.debug("Could not close MIDI output port: %s", exc)
        self._port = None
        self._port_name = ""
        self._note_counts.clear()

    def close_port(self) -> None:
        with self._lock:
            self._close_locked()

    def note_on(self, note: int | None, velocity: int = 100) -> None:
        if note is None:
            return
        try:
            note_number = int(note)
            velocity_number = int(velocity)
        except (TypeError, ValueError, OverflowError):
            return
        if not 0 <= note_number <= 127:
            return
        velocity_number = max(1, min(127, velocity_number))
        with self._lock:
            if self._port is None:
                raise PlaybackOutputError(
                    "MIDI output is enabled, but no output port is open."
                )
            count = self._note_counts.get(note_number, 0)
            if count == 0:
                try:
                    self._port.send_message([0x90, note_number, velocity_number])
                except Exception as exc:
                    # A failed driver call may have sent the note-on partially.
                    # Keep a provisional reference until a compensating note-off
                    # succeeds, so a later global cleanup can retry it.
                    self._note_counts[note_number] = 1
                    try:
                        self._send_note_off_locked(note_number)
                    except PlaybackOutputError:
                        logger.exception(
                            "Could not compensate a partially sent MIDI note %s; "
                            "keeping it active for cleanup retry",
                            note_number,
                        )
                    else:
                        self._note_counts.pop(note_number, None)
                    raise PlaybackOutputError(
                        f"Could not send MIDI note {note_number}: {exc}"
                    ) from exc
            self._note_counts[note_number] = count + 1

    def note_off(self, note: int | None) -> None:
        if note is None:
            return
        try:
            note_number = int(note)
        except (TypeError, ValueError, OverflowError):
            return
        if not 0 <= note_number <= 127:
            return
        with self._lock:
            if self._port is None:
                raise PlaybackOutputError(
                    "Cannot release a MIDI note because no output port is open."
                )
            count = self._note_counts.get(note_number, 0)
            if count <= 1:
                # Preserve the held-note reference if key-up fails so a later
                # all-notes-off/cleanup call can retry the same MIDI release.
                self._send_note_off_locked(note_number)
                self._note_counts.pop(note_number, None)
            else:
                self._note_counts[note_number] = count - 1

    def all_notes_off(self) -> None:
        with self._lock:
            if self._port is None:
                self._note_counts.clear()
                return
            failures = []
            for note in tuple(self._note_counts):
                try:
                    self._send_note_off_locked(note)
                except PlaybackOutputError as exc:
                    failures.append((note, exc))
                else:
                    self._note_counts.pop(note, None)
            if failures:
                note, error = failures[0]
                raise PlaybackOutputError(
                    f"Could not release {len(failures)} MIDI note(s); "
                    f"the first failed note was {note}: {error}"
                ) from error
