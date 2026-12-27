from __future__ import annotations

import math

import pytest

from astrakeys_core.settings_validation import (
    bounded_float,
    bounded_int,
    normalize_audio_volume,
    normalize_delay_range,
    normalize_mode,
    normalize_speed,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1, 1),
        (2, 2),
        (0, 1),
        (3, 2),
        (-1, 1),
        ("2", 2),
        ("invalid", 1),
        (None, 1),
        (True, 1),
    ],
)
def test_normalize_mode_accepts_only_the_two_supported_modes(value, expected):
    assert normalize_mode(value) == expected


@pytest.mark.parametrize(
    ("minimum", "maximum", "expected"),
    [
        (-20, 600, (0, 500)),
        (250, 100, (200, 200)),
        ("bad", None, (0, 10)),
        (120, 90, (120, 120)),
        (80, 450, (80, 450)),
    ],
)
def test_normalize_delay_range_clamps_values_and_keeps_bounds_ordered(
    minimum, maximum, expected
):
    assert normalize_delay_range(minimum, maximum) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.5, 0.5),
        (1.0, 1.0),
        (2.0, 2.0),
        (0.1, 0.5),
        (8.0, 2.0),
        (float("nan"), 1.0),
        (float("inf"), 1.0),
        ("not-a-number", 1.0),
        (True, 1.0),
    ],
)
def test_normalize_speed_is_finite_and_matches_the_ui_range(value, expected):
    assert normalize_speed(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.0, 0.0),
        (0.7, 0.7),
        (1.0, 1.0),
        (-0.1, 0.0),
        (1.5, 1.0),
        (float("nan"), 0.7),
        (float("-inf"), 0.7),
        ("broken", 0.7),
    ],
)
def test_normalize_audio_volume_is_finite_and_normalized(value, expected):
    assert normalize_audio_volume(value) == expected


def test_bounded_numeric_helpers_reject_boolean_and_non_finite_values():
    assert bounded_int(True, default=3, minimum=0, maximum=10) == 3
    assert bounded_int(float("inf"), default=3, minimum=0, maximum=10) == 3
    assert bounded_float(False, default=0.25, minimum=0.0, maximum=1.0) == 0.25
    assert bounded_float(math.nan, default=0.25, minimum=0.0, maximum=1.0) == 0.25
