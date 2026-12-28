from __future__ import annotations

import hashlib
import threading

from astrakeys_platform import updater


class FakeResponse:
    def __init__(self, chunks, *, content_length=None):
        self._chunks = list(chunks)
        self.headers = {}
        if content_length is not None:
            self.headers["content-length"] = str(content_length)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size):
        yield from self._chunks


def test_wait_for_update_resume_returns_immediately_without_pause():
    assert updater.wait_for_update_resume() is True


def test_wait_for_update_resume_stops_when_cancelled_while_paused():
    pause_event = threading.Event()
    cancel_event = threading.Event()
    cancel_event.set()

    assert updater.wait_for_update_resume(pause_event, cancel_event) is False


def test_download_asset_writes_verified_size_and_reports_progress(tmp_path, monkeypatch):
    destination = tmp_path / "asset.bin"
    progress = []
    response = FakeResponse([b"abc", b"de"], content_length=5)
    monkeypatch.setattr(updater.requests, "get", lambda *_args, **_kwargs: response)

    ok, error = updater.download_asset_to_file(
        "https://github.com/sqeuka/AstraKeys/releases/download/v1.0/asset.bin",
        destination,
        progress_callback=progress.append,
        expected_size=5,
    )

    assert ok is True
    assert error is None
    assert destination.read_bytes() == b"abcde"
    assert progress[-1] == 100


def test_download_asset_rejects_invalid_size_before_network_request(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(updater.requests, "get", lambda *_a, **_k: called.append(True))
    ok, error = updater.download_asset_to_file(
        "https://example.invalid/asset.bin",
        tmp_path / "asset.bin",
        expected_size=0,
    )

    assert ok is False
    assert "size" in error.lower()
    assert called == []


def test_download_asset_removes_partial_file_when_stream_exceeds_limit(tmp_path, monkeypatch):
    destination = tmp_path / "asset.bin"
    response = FakeResponse([b"too-large"], content_length=2)
    monkeypatch.setattr(updater.requests, "get", lambda *_args, **_kwargs: response)

    ok, error = updater.download_asset_to_file(
        "https://github.com/sqeuka/AstraKeys/releases/download/v1.0/asset.bin",
        destination,
        expected_size=2,
        max_retries=1,
    )

    assert ok is False
    assert "exceeds" in error.lower()
    assert not destination.exists()


def test_download_asset_removes_partial_file_when_cancelled(tmp_path, monkeypatch):
    destination = tmp_path / "asset.bin"
    cancel_event = threading.Event()

    def chunks(_chunk_size):
        yield b"first"
        cancel_event.set()
        yield b"second"

    class CancellingResponse(FakeResponse):
        def iter_content(self, chunk_size):
            yield from chunks(chunk_size)

    response = CancellingResponse([], content_length=11)
    monkeypatch.setattr(updater.requests, "get", lambda *_args, **_kwargs: response)

    ok, error = updater.download_asset_to_file(
        "https://github.com/sqeuka/AstraKeys/releases/download/v1.0/asset.bin",
        destination,
        cancel_event=cancel_event,
    )

    assert ok is False
    assert error == "__cancelled__"
    assert not destination.exists()


def test_sha256_file_matches_standard_digest(tmp_path):
    payload = b"AstraKeys updater verification"
    path = tmp_path / "asset.bin"
    path.write_bytes(payload)

    assert updater.sha256_file(path) == hashlib.sha256(payload).hexdigest()


def test_self_update_rejects_non_packaged_launch():
    import pytest

    with pytest.raises(RuntimeError, match="packaged EXE"):
        updater.perform_replacement_and_restart("update.exe", "AstraKeys.exe", False)

def test_self_update_support_requires_a_packaged_windows_astrakeys_executable():
    assert updater.is_self_update_supported(
        True, "/app/AstraKeys-full.exe", platform_name="nt"
    )
    assert updater.is_self_update_supported(
        True, "/app/AstraKeys.exe", platform_name="nt"
    )
    assert not updater.is_self_update_supported(
        True, "/app/AstraKeys-full", platform_name="nt"
    )
    assert not updater.is_self_update_supported(
        True, "/app/AstraKeys-full.exe", platform_name="posix"
    )
    assert not updater.is_self_update_supported(
        False, "/app/AstraKeys-full.exe", platform_name="nt"
    )


def test_self_update_target_names_are_limited_to_official_full_and_lite_exes():
    assert updater.is_valid_update_target_name("AstraKeys-full.exe")
    assert updater.is_valid_update_target_name("AstraKeys-lite.exe")
    assert not updater.is_valid_update_target_name("AstraKeys.exe")
    assert not updater.is_valid_update_target_name("../AstraKeys-full.exe")
    assert not updater.is_valid_update_target_name('AstraKeys-full.exe" & calc & "')

def test_replacement_script_waits_for_current_pid_and_rolls_back_failed_swaps(
    tmp_path, monkeypatch
):
    import pytest

    current = tmp_path / "AstraKeys-full.exe"
    current.write_bytes(b"old executable")
    process_id = 12345
    temporary = tmp_path / f".AstraKeys-lite-{process_id}-update.exe"
    temporary.write_bytes(b"new executable")
    launched = []

    monkeypatch.setattr(updater.sys, "argv", [str(current)])
    monkeypatch.setattr(updater, "is_self_update_supported", lambda *_args: True)
    monkeypatch.setattr(
        updater.os, "getpid", lambda: process_id
    )
    monkeypatch.setattr(
        updater.os, "startfile", lambda path: launched.append(path), raising=False
    )

    with pytest.raises(SystemExit) as stopped:
        updater.perform_replacement_and_restart(
            str(temporary), "AstraKeys-lite.exe", True
        )

    assert stopped.value.code == 0
    assert len(launched) == 1
    script = (tmp_path / "update.bat").read_text(encoding="utf-8")
    assert f'tasklist /fi "PID eq {process_id}"' in script
    assert 'tasklist /fi "IMAGENAME eq AstraKeys-full.exe"' not in script
    assert 'if not exist ".AstraKeys-lite-12345-update.exe" goto rollback' in script
    assert 'if exist ".AstraKeys-lite-12345-update.exe" goto rollback' in script
    assert 'move /y "AstraKeys-full.exe.bak" "AstraKeys-full.exe"' in script
    assert 'if /I not "AstraKeys-lite.exe"=="AstraKeys-full.exe" (' in script
    assert 'move /y "AstraKeys-lite.exe" "AstraKeys-lite.exe.update.bak"' in script
    assert 'set "target_existed=0"' in script
    assert 'set "target_swap_started=0"' in script
    assert 'set "target_swap_started=1"' in script
    assert 'if "%target_swap_started%"=="1" if /I not "AstraKeys-lite.exe"=="AstraKeys-full.exe" (' in script

    assert 'set "target_existed=1"' in script
    assert 'if "%target_existed%"=="0" if exist "AstraKeys-lite.exe" del /f /q "AstraKeys-lite.exe" >nul 2>&1' in script

    assert 'move /y "AstraKeys-lite.exe.update.bak" "AstraKeys-lite.exe"' in script
    assert 'if exist "AstraKeys-lite.exe" del /f /q "AstraKeys-lite.exe" >nul 2>&1' in script

    assert 'if exist "AstraKeys-full.exe" start "" "AstraKeys-full.exe"' in script

