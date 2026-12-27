"""Validation helpers for persisted AstraKeys user and song-profile settings."""

from __future__ import annotations

import math


def bounded_int(
    value: object,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    """Parse an integer setting and clamp it to the UI-supported range."""
    if isinstance(value, bool):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(minimum, min(maximum, parsed))


def bounded_float(
    value: object,
    *,
    default: float,
    minimum: float,
    maximum: float,
) -> float:
    """Parse a finite float setting and clamp it to the UI-supported range."""
    if isinstance(value, bool):
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(parsed):
        return default
    return max(minimum, min(maximum, parsed))


def normalize_mode(value: object, *, default: int = 1) -> int:
    """AstraKeys currently exposes two playback modes, numbered 1 and 2."""
    return bounded_int(value, default=default, minimum=1, maximum=2)


def normalize_delay_range(
    minimum_value: object,
    maximum_value: object,
    *,
    minimum_default: int = 0,
    maximum_default: int = 10,
) -> tuple[int, int]:
    """Normalize randomized key-delay bounds to the settings sliders."""
    minimum = bounded_int(
        minimum_value,
        default=minimum_default,
        minimum=0,
        maximum=200,
    )
    maximum = bounded_int(
        maximum_value,
        default=maximum_default,
        minimum=0,
        maximum=500,
    )
    if maximum < minimum:
        maximum = minimum
    return minimum, maximum


def normalize_speed(value: object, *, default: float = 1.0) -> float:
    """Clamp playback speed to the app and song-profile controls' 0.5×–2× range."""
    return bounded_float(
        value,
        default=default,
        minimum=0.5,
        maximum=2.0,
    )


def normalize_audio_volume(
    value: object,
    *,
    default: float = 0.7,
) -> float:
    """Clamp master audio volume to a finite normalized 0.0–1.0 value."""
    return bounded_float(
        value,
        default=default,
        minimum=0.0,
        maximum=1.0,
    )
