from __future__ import annotations

from array import array

import pytest

from astrakeys_core.audio import synthesize_audio_block_into
from astrakeys_core.native_audio import (
    native_audio_available,
    render_native_audio_block,
)


def test_native_renderer_matches_numpy_free_reference_output():
    if not native_audio_available():
        pytest.skip("Rust audio core is not built in this environment")

    voices = {
        69: {
            "freq": 440.0,
            "start_frame": 0,
            "release_frame": None,
            "velocity": 0.8,
        },
        60: {
            "freq": 261.63,
            "start_frame": 23,
            "release_frame": 190,
            "velocity": 0.55,
        },
    }
    native_buffer = bytearray(512 * 2 * 4)
    reference_buffer = bytearray(512 * 2 * 4)

    removed_native = render_native_audio_block(
        voices,
        current_frame=0,
        frames=512,
        sample_rate=44100,
        volume=0.7,
        output_buffer=native_buffer,
    )
    removed_reference = synthesize_audio_block_into(
        voices,
        current_frame=0,
        frames=512,
        sample_rate=44100,
        volume=0.7,
        output_buffer=reference_buffer,
    )
    assert removed_native == removed_reference

    native_samples = array("f")
    native_samples.frombytes(native_buffer)
    reference_samples = array("f")
    reference_samples.frombytes(reference_buffer)
    assert len(native_samples) == len(reference_samples) == 1024
    assert all(
        abs(actual - expected) < 0.00002
        for actual, expected in zip(native_samples, reference_samples)
    )


def test_native_renderer_reports_finished_release_tails():
    if not native_audio_available():
        pytest.skip("Rust audio core is not built in this environment")

    voices = {
        60: {
            "freq": 261.63,
            "start_frame": 0,
            "release_frame": 0,
            "velocity": 1.0,
        }
    }
    buffer = bytearray(512 * 2 * 4)
    removed = render_native_audio_block(
        voices,
        current_frame=44100,
        frames=512,
        sample_rate=44100,
        volume=1.0,
        output_buffer=buffer,
    )
    assert removed == [60]


def test_native_audio_bridge_returns_fallback_when_library_is_missing(monkeypatch):
    from astrakeys_core import native_playback

    monkeypatch.setattr(native_playback, "_NATIVE_LIBRARY", None)
    assert native_audio_available() is False
    assert render_native_audio_block(
        {},
        current_frame=0,
        frames=4,
        sample_rate=44100,
        volume=1.0,
        output_buffer=bytearray(4 * 2 * 4),
    ) is None
