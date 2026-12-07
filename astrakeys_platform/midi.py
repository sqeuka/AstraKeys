"""MIDI output device service for AstraKeys desktop editions."""

import logging
import threading
from typing import Any

_DEFAULT = object()
logger = logging.getLogger("AstraKeys.midi")


class MidiOutputService:
    """Owns the MIDI output port and balances overlapping note-on/off events."""

    def __init__(self, *, mido_module: Any = _DEFAULT):
        if mido_module is _DEFAULT:
            try:
                import mido as mido_module
            except Exception:  # noqa: BLE001 - MIDI output is optional
                mido_module = None

        self._mido = mido_module
        self._port = None
        self._port_name = ""
        self._note_counts: dict[int, int] = {}
        self._lock = threading.RLock()

    @property
    def available(self) -> bool:
        return self._mido is not None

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
            return list(self._mido.get_output_names())
        except Exception as exc:  # noqa: BLE001 - backend errors differ by MIDI driver
            logger.debug("Could not enumerate MIDI output devices: %s", exc)
            return []

    def open_port(self, port_name: str) -> tuple[bool, str | None]:
        if not self.available:
            return False, "mido not installed"
        normalized_name = str(port_name or "").strip()
        if not normalized_name:
            return False, "MIDI output port name is empty"

        with self._lock:
            if not self._close_locked():
                return False, "Could not close the previous MIDI output port"
            try:
                self._port = self._mido.open_output(normalized_name)
                self._port_name = normalized_name
                return True, None
            except Exception as exc:  # noqa: BLE001 - backend errors differ by MIDI driver
                logger.warning("Could not open MIDI output %r: %s", normalized_name, exc)
                self._port = None
                self._port_name = ""
                self._note_counts.clear()
                return False, str(exc)

    def _send_note_off_locked(self, note: int) -> bool:
        if self._port is None:
            return False
        try:
            self._port.send(
                self._mido.Message("note_off", note=int(note), velocity=0)
            )
            return True
        except Exception as exc:  # noqa: BLE001 - device can disappear during release
            logger.debug("Could not release MIDI note %s: %s", note, exc)
            return False

    def _close_locked(self) -> bool:
        if self._port is None:
            self._port_name = ""
            self._note_counts.clear()
            return True

        for note in tuple(self._note_counts):
            if self._send_note_off_locked(note):
                self._note_counts.pop(note, None)
        try:
            self._port.close()
        except Exception as exc:  # noqa: BLE001 - device can disappear during close
            logger.warning("Could not close MIDI output port: %s", exc)
            return False

        self._port = None
        self._port_name = ""
        self._note_counts.clear()
        return True

    def close_port(self) -> bool:
        with self._lock:
            return self._close_locked()

    def note_on(self, note: int | None, velocity: int = 100) -> None:
        if note is None:
            return
        try:
            note_number = int(note)
            velocity_number = int(velocity)
        except (TypeError, ValueError, OverflowError):
            return
        if not 0 <= note_number <= 127 or velocity_number < 0:
            return
        velocity_number = min(127, velocity_number)
        if velocity_number == 0:
            # MIDI defines note-on with velocity zero as note-off.
            self.note_off(note_number)
            return

        with self._lock:
            if self._port is None:
                return
            count = self._note_counts.get(note_number, 0)
            if count == 0:
                try:
                    self._port.send(
                        self._mido.Message(
                            "note_on",
                            note=note_number,
                            velocity=velocity_number,
                        )
                    )
                except Exception as exc:  # noqa: BLE001 - device can disappear during playback
                    logger.warning("Could not start MIDI note %s: %s", note_number, exc)
                    return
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
                return
            count = self._note_counts.get(note_number, 0)
            if count <= 0:
                # A stale/unpaired key-up must not silence another active
                # source's note on the same MIDI output device.
                return
            if count == 1:
                if self._send_note_off_locked(note_number):
                    self._note_counts.pop(note_number, None)
            else:
                self._note_counts[note_number] = count - 1

    def all_notes_off(self) -> None:
        with self._lock:
            if self._port is None:
                self._note_counts.clear()
                return
            for note in tuple(self._note_counts):
                if self._send_note_off_locked(note):
                    self._note_counts.pop(note, None)
