from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from astrakeys_core import transcription


def test_transcription_rejects_missing_source_before_backend_selection(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        transcription,
        "pick_backend",
        lambda _choice: pytest.fail("backend selection should not run"),
    )

    with pytest.raises(FileNotFoundError, match="Медиафайл не найден"):
        transcription.transcribe_audio(tmp_path / "missing.wav")


def test_auto_device_uses_cpu_when_torch_has_no_cuda(monkeypatch):
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: False)
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    assert transcription.pick_device("auto") == "cpu"


def test_explicit_cuda_requires_available_device(monkeypatch):
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: False)
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    with pytest.raises(RuntimeError, match="CUDA"):
        transcription.pick_device("cuda")


def test_explicit_cuda_is_kept_when_available(monkeypatch):
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: True)
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    assert transcription.pick_device("cuda") == "cuda"


def test_checkpoint_download_uses_unique_atomic_temp_file(tmp_path, monkeypatch):
    checkpoint = tmp_path / "model.pth"
    monkeypatch.setattr(transcription, "BD_CKPT", checkpoint)
    monkeypatch.setattr(transcription, "BD_MIN_BYTES", 8)
    monkeypatch.setattr(transcription, "BD_EXPECTED_BYTES", 8)
    monkeypatch.setattr(
        transcription,
        "BD_SHA256",
        "ef797c8118f02dfb649607dd5d3f8c7623048c9c063d532cc95c5ed7a898a64f",
    )

    class Response:
        @property
        def headers(self):
            return {"content-length": "8"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            assert chunk_size == 1024 * 1024
            yield b"1234"
            yield b"5678"

    monkeypatch.setattr(transcription.requests, "get", lambda *args, **kwargs: Response())
    messages = []
    transcription._download_bytedance_checkpoint(messages.append)

    assert checkpoint.read_bytes() == b"12345678"
    assert not list(tmp_path.glob("*.part"))
    assert messages


def test_checkpoint_download_rejects_content_length_mismatch(tmp_path, monkeypatch):
    checkpoint = tmp_path / "model.pth"
    monkeypatch.setattr(transcription, "BD_CKPT", checkpoint)
    monkeypatch.setattr(transcription, "BD_MIN_BYTES", 4)
    monkeypatch.setattr(transcription, "BD_EXPECTED_BYTES", 8)

    class Response:
        @property
        def headers(self):
            return {"content-length": "8"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield b"1234"

    monkeypatch.setattr(transcription.requests, "get", lambda *args, **kwargs: Response())

    with pytest.raises(RuntimeError, match="Content-Length"):
        transcription._download_bytedance_checkpoint(lambda _message: None)

    assert not checkpoint.exists()
    assert not list(tmp_path.glob("*.part"))



def test_existing_checkpoint_is_reverified_by_checksum(tmp_path, monkeypatch):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"12345678")
    monkeypatch.setattr(transcription, "BD_CKPT", checkpoint)
    monkeypatch.setattr(transcription, "BD_EXPECTED_BYTES", 8)
    monkeypatch.setattr(
        transcription,
        "BD_SHA256",
        "0" * 64,
    )
    transcription._VERIFIED_BD_CHECKPOINT = None

    assert not transcription._has_valid_bytedance_checkpoint(checkpoint)


def test_checkpoint_redownloads_invalid_existing_model(tmp_path, monkeypatch):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"bad-cache")
    monkeypatch.setattr(transcription, "BD_CKPT", checkpoint)
    monkeypatch.setattr(transcription, "BD_MIN_BYTES", 8)
    monkeypatch.setattr(transcription, "BD_EXPECTED_BYTES", 8)
    monkeypatch.setattr(
        transcription,
        "BD_SHA256",
        "ef797c8118f02dfb649607dd5d3f8c7623048c9c063d532cc95c5ed7a898a64f",
    )
    transcription._VERIFIED_BD_CHECKPOINT = None

    class Response:
        @property
        def headers(self):
            return {"content-length": "8"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield b"12345678"

    monkeypatch.setattr(
        transcription.requests,
        "get",
        lambda *args, **kwargs: Response(),
    )
    transcription._download_bytedance_checkpoint(lambda _message: None)

    assert checkpoint.read_bytes() == b"12345678"
    assert transcription._has_valid_bytedance_checkpoint(checkpoint)
    assert not list(tmp_path.glob("*.part"))


def test_available_backends_reports_transkun_before_bytedance(monkeypatch):
    availability = {
        "transkun": True,
        "piano_transcription_inference": True,
    }
    monkeypatch.setattr(
        transcription,
        "_module_available",
        lambda name: availability.get(name, False),
    )
    monkeypatch.setattr(transcription.shutil, "which", lambda name: None)

    assert transcription.available_transcription_backends() == (
        "transkun",
        "bytedance",
    )


def test_pick_backend_auto_prefers_transkun_and_rejects_missing_backends(monkeypatch):
    monkeypatch.setattr(
        transcription,
        "available_transcription_backends",
        lambda: ("transkun", "bytedance"),
    )
    assert transcription.pick_backend("auto") == "transkun"

    monkeypatch.setattr(
        transcription,
        "available_transcription_backends",
        lambda: (),
    )
    with pytest.raises(RuntimeError, match="Transkun"):
        transcription.pick_backend("auto")


def test_pick_backend_rejects_unknown_or_unavailable_explicit_choice(monkeypatch):
    monkeypatch.setattr(
        transcription,
        "available_transcription_backends",
        lambda: ("transkun",),
    )

    with pytest.raises(ValueError, match="Неизвестный backend"):
        transcription.pick_backend("other")
    with pytest.raises(RuntimeError, match="piano_transcription_inference"):
        transcription.pick_backend("bytedance")


def test_find_ffmpeg_prefers_path_then_falls_back_to_imageio(monkeypatch):
    monkeypatch.setattr(transcription.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    assert transcription.find_ffmpeg() == "/usr/bin/ffmpeg"

    monkeypatch.setattr(transcription.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        transcription,
        "_module_available",
        lambda name: name == "imageio_ffmpeg",
    )
    monkeypatch.setitem(
        sys.modules,
        "imageio_ffmpeg",
        SimpleNamespace(get_ffmpeg_exe=lambda: "/bundled/ffmpeg"),
    )
    assert transcription.find_ffmpeg() == "/bundled/ffmpeg"


def test_find_ffmpeg_reports_missing_system_and_bundled_executable(monkeypatch):
    monkeypatch.setattr(transcription.shutil, "which", lambda name: None)
    monkeypatch.setattr(transcription, "_module_available", lambda name: False)

    with pytest.raises(RuntimeError, match="FFmpeg не найден"):
        transcription.find_ffmpeg()


def test_extract_audio_invokes_ffmpeg_and_checks_output(tmp_path, monkeypatch):
    source = tmp_path / "input.mp4"
    source.write_bytes(b"video")
    destination = tmp_path / "output.wav"
    commands = []

    monkeypatch.setattr(
        transcription,
        "find_ffmpeg",
        lambda: "/usr/bin/ffmpeg",
    )

    def fake_run(command, **kwargs):
        commands.append((command, kwargs))
        destination.write_bytes(b"wav")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(transcription.subprocess, "run", fake_run)
    transcription.extract_audio(source, destination)

    command, kwargs = commands[0]
    assert command[0] == "/usr/bin/ffmpeg"
    assert command[command.index("-i") + 1] == str(source)
    assert command[-1] == str(destination)
    assert "-vn" in command
    assert "-ar" in command and "44100" in command
    assert kwargs["timeout"] == 3600
    assert kwargs["check"] is False
    assert destination.read_bytes() == b"wav"


def test_extract_audio_reports_ffmpeg_failure_and_stderr(tmp_path, monkeypatch):
    source = tmp_path / "input.wav"
    source.write_bytes(b"source")
    destination = tmp_path / "output.wav"
    monkeypatch.setattr(transcription, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(
        transcription.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=1,
            stderr="unsupported codec",
        ),
    )

    with pytest.raises(RuntimeError, match="unsupported codec"):
        transcription.extract_audio(source, destination)


def test_transkun_transcription_runs_in_temp_directory_and_reads_midi(
    tmp_path, monkeypatch
):
    source = tmp_path / "piano.wav"
    source.write_bytes(b"audio")
    extracted = []
    commands = []
    parsed = [(0.0, 0.25, 60, 100)]

    monkeypatch.setattr(transcription, "pick_backend", lambda _choice: "transkun")
    monkeypatch.setattr(transcription, "pick_device", lambda _choice: "cpu")
    monkeypatch.setattr(
        transcription.shutil,
        "which",
        lambda name: "/tools/transkun" if name == "transkun" else None,
    )

    def fake_extract_audio(source_path, destination):
        extracted.append((Path(source_path), Path(destination)))
        Path(destination).write_bytes(b"wav")

    def fake_run(command, **kwargs):
        commands.append((command, kwargs))
        Path(command[2]).write_bytes(b"MThd")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(transcription, "extract_audio", fake_extract_audio)
    monkeypatch.setattr(transcription.subprocess, "run", fake_run)
    monkeypatch.setattr(
        transcription,
        "read_midi",
        lambda path, **kwargs: parsed if Path(path).is_file() and kwargs == {
            "include_drums": True,
            "respect_sustain": True,
        } else pytest.fail("unexpected MIDI read arguments"),
    )
    messages = []

    result = transcription.transcribe_audio(
        source,
        backend_choice="transkun",
        device_choice="cpu",
        log=messages.append,
    )

    assert result == parsed
    assert extracted and extracted[0][0] == source
    command, kwargs = commands[0]
    assert command[:2] == ["/tools/transkun", str(extracted[0][1])]
    assert command[3:] == ["--device", "cpu"]
    assert kwargs["timeout"] == 3600
    assert kwargs["check"] is False
    assert messages


def test_transkun_transcription_fails_clearly_when_executable_is_missing(
    tmp_path, monkeypatch
):
    source = tmp_path / "piano.wav"
    source.write_bytes(b"audio")
    monkeypatch.setattr(transcription, "pick_backend", lambda _choice: "transkun")
    monkeypatch.setattr(transcription, "pick_device", lambda _choice: "cpu")
    monkeypatch.setattr(transcription.shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        transcription,
        "extract_audio",
        lambda _source, destination: Path(destination).write_bytes(b"wav"),
    )

    with pytest.raises(RuntimeError, match="Команда transkun не найдена"):
        transcription.transcribe_audio(source, backend_choice="transkun")


def test_transkun_transcription_includes_process_error_details(
    tmp_path, monkeypatch
):
    source = tmp_path / "piano.wav"
    source.write_bytes(b"audio")
    monkeypatch.setattr(transcription, "pick_backend", lambda _choice: "transkun")
    monkeypatch.setattr(transcription, "pick_device", lambda _choice: "cpu")
    monkeypatch.setattr(
        transcription.shutil,
        "which",
        lambda name: "/tools/transkun" if name == "transkun" else None,
    )
    monkeypatch.setattr(
        transcription,
        "extract_audio",
        lambda _source, destination: Path(destination).write_bytes(b"wav"),
    )
    monkeypatch.setattr(
        transcription.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=2,
            stdout="",
            stderr="model failed",
        ),
    )

    with pytest.raises(RuntimeError, match="model failed"):
        transcription.transcribe_audio(source, backend_choice="transkun")
