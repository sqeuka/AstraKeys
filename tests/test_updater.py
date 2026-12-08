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


def test_retry_backoff_is_interruptible_by_cancellation(tmp_path, monkeypatch):
    destination = tmp_path / "asset.bin"
    cancel_event = threading.Event()
    calls = []

    class BrokenResponse(FakeResponse):
        def raise_for_status(self):
            raise updater.requests.RequestException("temporary network error")

    response = BrokenResponse([])
    monkeypatch.setattr(
        updater.requests,
        "get",
        lambda *_args, **_kwargs: calls.append(True) or response,
    )
    monkeypatch.setattr(
        updater.time,
        "sleep",
        lambda _seconds: cancel_event.set(),
    )

    ok, error = updater.download_asset_to_file(
        "https://example.invalid/asset.bin",
        destination,
        cancel_event=cancel_event,
    )

    assert ok is False
    assert error == "__cancelled__"
    assert len(calls) == 1
    assert not destination.exists()


def test_download_uses_a_bounded_connect_and_read_timeout(tmp_path, monkeypatch):
    response = FakeResponse([b"data"], content_length=4)
    seen = []

    def get(*_args, **kwargs):
        seen.append(kwargs.get("timeout"))
        return response

    monkeypatch.setattr(updater.requests, "get", get)

    ok, error = updater.download_asset_to_file(
        "https://example.invalid/asset.bin",
        tmp_path / "asset.bin",
        expected_size=4,
    )

    assert ok is True
    assert error is None
    assert seen == [updater.UPDATE_HTTP_TIMEOUT]
    assert updater.UPDATE_HTTP_TIMEOUT == (5, 15)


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
