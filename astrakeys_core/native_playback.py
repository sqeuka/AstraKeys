"""Optional ctypes bridge to the Rust playback core.

The application remains fully functional when the native library is absent:
callers receive None and retain the pure-Python implementation.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

logger = logging.getLogger("AstraKeys.native_playback")

# The native spin is deliberately limited to the last 500 microseconds of a
# deadline. Longer waits remain cancellable in the Python transport loop.
MAX_NATIVE_SPIN_NS = 2_000_000


class _PlaybackInputEvent(ctypes.Structure):
    _fields_ = [
        ("event_time_seconds", ctypes.c_double),
        ("key_id", ctypes.c_uint64),
        ("action", ctypes.c_uint8),
        ("ctrl", ctypes.c_uint8),
    ]


class _ScheduledPlaybackEvent(ctypes.Structure):
    _fields_ = [
        ("deadline_seconds", ctypes.c_double),
        ("key_id", ctypes.c_uint64),
        ("action", ctypes.c_uint8),
        ("ctrl", ctypes.c_uint8),
    ]


def _library_filename() -> str:
    if sys.platform == "win32":
        return "astrakeys_playback.dll"
    if sys.platform == "darwin":
        return "libastrakeys_playback.dylib"
    return "libastrakeys_playback.so"


def _candidate_library_paths() -> tuple[Path, ...]:
    filename = _library_filename()
    package_native = Path(__file__).resolve().parent / "native" / filename
    development_native = (
        Path(__file__).resolve().parents[1] / "build" / "native" / filename
    )
    return package_native, development_native


def _load_native_library():
    for path in _candidate_library_paths():
        if not path.is_file():
            continue
        try:
            library = ctypes.CDLL(str(path))
            library.astrakeys_playback_abi_version.argtypes = []
            library.astrakeys_playback_abi_version.restype = ctypes.c_uint32
            if library.astrakeys_playback_abi_version() != 1:
                logger.warning("Ignoring incompatible AstraKeys Rust playback ABI: %s", path)
                continue

            library.astrakeys_schedule_timed.argtypes = [
                ctypes.POINTER(_PlaybackInputEvent),
                ctypes.c_size_t,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.POINTER(_ScheduledPlaybackEvent),
                ctypes.c_size_t,
            ]
            library.astrakeys_schedule_timed.restype = ctypes.c_int64
            library.astrakeys_spin_wait_ns.argtypes = [ctypes.c_uint64]
            library.astrakeys_spin_wait_ns.restype = ctypes.c_int32
            logger.debug("Loaded Rust playback core from %s", path)
            return library
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug("Could not load optional Rust playback core: %s", path, exc_info=True)
    return None


_NATIVE_LIBRARY = _load_native_library()


def native_library_available() -> bool:
    """Return whether a compatible native playback library was loaded."""
    return _NATIVE_LIBRARY is not None


def schedule_timed_events(
    events: Sequence[tuple[float, str, str, bool]],
    *,
    speed: float,
    limit_seconds: float,
    include_event_indices: bool = False,
) -> list[tuple[float, str, str, bool]] | list[tuple[int, float, str, str, bool]] | None:
    """Schedule validated Python events using Rust, or return None for fallback.

    Input tuples are (absolute_time_seconds, key, action, ctrl). Output tuples
    are (deadline_seconds, key, action, ctrl) in stable event order. When
    include_event_indices is true, the input event index is prepended so callers
    can safely rebuild schedules after a live transport-mode change.
    """
    library = _NATIVE_LIBRARY
    if library is None:
        return None
    if not events:
        return []

    action_codes = {"press": 1, "release": 2}
    action_names = {1: "press", 2: "release"}
    keys: list[str] = []
    input_array = (_PlaybackInputEvent * len(events))()

    try:
        for index, (event_time, key, action, ctrl) in enumerate(events):
            action_code = action_codes.get(str(action))
            if action_code is None or not isinstance(key, str):
                return None
            keys.append(key)
            input_array[index] = _PlaybackInputEvent(
                float(event_time),
                index,
                action_code,
                1 if bool(ctrl) else 0,
            )

        output_array = (_ScheduledPlaybackEvent * len(events))()
        count = library.astrakeys_schedule_timed(
            input_array,
            len(events),
            float(speed),
            float(limit_seconds),
            output_array,
            len(events),
        )
        if count < 0 or count > len(events):
            logger.debug("Rust playback scheduler returned status %s; using Python fallback", count)
            return None

        scheduled: list[tuple[float, str, str, bool]] = []
        for index in range(count):
            event = output_array[index]
            key_index = int(event.key_id)
            action_name = action_names.get(int(event.action))
            if key_index >= len(keys) or action_name is None:
                logger.debug("Rust playback scheduler returned an invalid event; using Python fallback")
                return None
            scheduled_event = (
                float(event.deadline_seconds),
                keys[key_index],
                action_name,
                bool(event.ctrl),
            )
            if include_event_indices:
                scheduled.append((key_index, *scheduled_event))
            else:
                scheduled.append(scheduled_event)
        return scheduled
    except (OverflowError, TypeError, ValueError, OSError):
        logger.debug("Rust playback scheduling failed; using Python fallback", exc_info=True)
        return None


def spin_wait_ns(duration_ns: int) -> bool:
    """Wait for a very short duration in Rust, if the native core is available."""
    library = _NATIVE_LIBRARY
    try:
        duration = int(duration_ns)
    except (TypeError, ValueError, OverflowError):
        return False
    if library is None or duration < 0 or duration > MAX_NATIVE_SPIN_NS:
        return False
    try:
        return library.astrakeys_spin_wait_ns(duration) == 0
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def normalize_windows_virtual_key(
    virtual_key: object,
    *,
    shift_pressed: bool = False,
    reported_alpha: bool = False,
    reported_upper: bool = False,
) -> str | None:
    """Normalize one Windows VK code using Rust when its optional symbol exists.

    The reported character flags preserve Caps Lock and Shift+Caps Lock
    semantics. None means the native symbol is absent or does not recognize
    the key, in which case the caller should use the Python compatibility path.
    """
    library = _NATIVE_LIBRARY
    if library is None:
        return None
    try:
        vk = int(virtual_key)
        if not 0 <= vk <= 0xFFFFFFFF:
            return None
        function = library.astrakeys_normalize_windows_vk
        function.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint8,
            ctypes.c_uint8,
            ctypes.c_uint8,
        ]
        function.restype = ctypes.c_int32
        codepoint = int(
            function(
                vk,
                1 if shift_pressed else 0,
                1 if reported_alpha else 0,
                1 if reported_upper else 0,
            )
        )
        if codepoint < 0 or codepoint > 0x10FFFF:
            return None
        return chr(codepoint)
    except (AttributeError, OverflowError, TypeError, ValueError, OSError):
        logger.debug(
            "Rust Windows key normalization unavailable; using Python fallback",
            exc_info=True,
        )
        return None
