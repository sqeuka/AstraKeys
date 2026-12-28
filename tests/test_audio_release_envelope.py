from __future__ import annotations

from array import array

import pytest

from astrakeys_core.audio import synthesize_audio_block, synthesize_audio_block_into
from astrakeys_core.native_audio import (
    native_audio_available,
    render_native_audio_block,
)


def _voice():
    return {
        69: {
            "freq": 137.0,
            "start_frame": 0,
            "release_frame": 0,
            "velocity": 1.0,
        }
    }


def _samples(buffer):
    result = array("f")
    result.frombytes(buffer)
    return list(result)


def test_python_buffer_renderer_reaches_silence_at_release_boundary():
    output = bytearray(3 * 2 * 4)

    removed = synthesize_audio_block_into(
        _voice(),
        current_frame=299,
        frames=3,
        sample_rate=1000.0,
        volume=1.0,
        output_buffer=output,
    )

    samples = _samples(output)
    assert 0.0 < max(abs(samples[0]), abs(samples[1])) < 0.0001
    assert samples[2:] == [0.0, 0.0, 0.0, 0.0]
    assert removed == [69]


def test_numpy_compatibility_renderer_reaches_silence_at_release_boundary():
    np = pytest.importorskip("numpy")
    stereo, removed = synthesize_audio_block(
        _voice(),
        current_frame=299,
        frames=3,
        sample_rate=1000.0,
        volume=1.0,
        np=np,
    )

    assert 0.0 < float(abs(stereo[0]).max()) < 0.0001
    assert (stereo[1:] == 0.0).all()
    assert removed == [69]


def test_native_renderer_reaches_silence_at_release_boundary():
    if not native_audio_available():
        pytest.skip("Rust audio core is not built in this environment")
    output = bytearray(3 * 2 * 4)

    removed = render_native_audio_block(
        _voice(),
        current_frame=299,
        frames=3,
        sample_rate=1000.0,
        volume=1.0,
        output_buffer=output,
    )

    samples = _samples(output)
    assert 0.0 < max(abs(samples[0]), abs(samples[1])) < 0.0001
    assert samples[2:] == [0.0, 0.0, 0.0, 0.0]
    assert removed == [69]
