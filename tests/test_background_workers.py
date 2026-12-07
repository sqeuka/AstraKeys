from __future__ import annotations

import hashlib
from pathlib import Path

from astrakeys_app import background_workers as workers


def test_bulk_playlist_worker_forwards_progress_and_results(monkeypatch):
    captured = []
    progress = []

    def fake_load(sources, *, progress, cancel_event=None):
        assert sources == ["collection.zip"]
        progress(1, 2, "first song")
        return [("first song", "qwe")], ["one warning"]

    monkeypatch.setattr(workers, "load_playlist_sources", fake_load)
    worker = workers.BulkPlaylistImportWorker(["collection.zip"])
    worker.progress.connect(lambda *args: progress.append(args))
    worker.completed.connect(lambda songs, errors: captured.append((songs, errors)))

    worker.run()

    assert progress == [(1, 2, "first song")]
    assert captured == [([("first song", "qwe")], ["one warning"])]


def test_shared_and_release_catalog_workers_report_errors(monkeypatch):
    results = []
    shared = workers.SharedCatalogWorker()
    release = workers.ReleaseCatalogWorker()
    shared.completed.connect(lambda songs, error: results.append(("shared", songs, error)))
    release.completed.connect(lambda songs, error: results.append(("release", songs, error)))

    monkeypatch.setattr(
        workers,
        "load_shared_catalog",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    monkeypatch.setattr(
        workers,
        "fetch_release_catalog",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("unavailable")),
    )

    shared.run()
    release.run()

    assert results == [
        ("shared", [], "offline"),
        ("release", [], "unavailable"),
    ]



def test_catalog_workers_stop_without_network_requests_when_cancelled(monkeypatch):
    calls = []

    monkeypatch.setattr(
        workers,
        "load_shared_catalog",
        lambda **_kwargs: calls.append("shared") or [],
    )
    monkeypatch.setattr(
        workers,
        "fetch_release_catalog",
        lambda **_kwargs: calls.append("release") or [],
    )

    shared = workers.SharedCatalogWorker()
    release = workers.ReleaseCatalogWorker()
    shared.cancel()
    release.cancel()
    results = []
    shared.completed.connect(lambda songs, error: results.append(("shared", songs, error)))
    release.completed.connect(lambda songs, error: results.append(("release", songs, error)))

    shared.run()
    release.run()

    assert calls == []
    assert results == [
        ("shared", [], "__cancelled__"),
        ("release", [], "__cancelled__"),
    ]


def test_bulk_import_worker_does_not_publish_partial_results_after_cancel(monkeypatch):
    progress_calls = []
    calls = []

    def fake_load(sources, *, progress, cancel_event):
        calls.append(cancel_event)
        cancel_event.set()
        progress(1, 1, "first")
        return [("partial", "q")], []

    monkeypatch.setattr(workers, "load_playlist_sources", fake_load)
    worker = workers.BulkPlaylistImportWorker(["collection.zip"])
    results = []
    worker.completed.connect(lambda songs, errors: results.append((songs, errors)))

    worker.run()

    assert len(calls) == 1
    assert results == [([], [])]


def test_update_download_worker_verifies_checksum_and_emits_completion(tmp_path, monkeypatch):
    payload = b"validated AstraKeys update"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(workers.sys, "argv", [str(tmp_path / "AstraKeys.exe")])

    def fake_download(_url, destination, *, progress_callback, pause_event, cancel_event, expected_size):
        Path(destination).write_bytes(payload)
        progress_callback(100)
        return True, None

    class ChecksumResponse:
        text = f"{digest}  AstraKeys-full.exe"

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

    monkeypatch.setattr(workers, "download_asset_to_file", fake_download)
    monkeypatch.setattr(workers.requests, "get", lambda *_a, **_k: ChecksumResponse())
    monkeypatch.setattr(workers, "parse_checksum_file", lambda _text, _filename: digest)

    completed = []
    progress = []
    worker = workers.UpdateDownloadWorker(
        {
            "variants": {
                "full": {
                    "filename": "AstraKeys-full.exe",
                    "url": "https://github.com/sqeuka/AstraKeys/releases/download/v2.0/AstraKeys-full.exe",
                    "checksum_url": "https://github.com/sqeuka/AstraKeys/releases/download/v2.0/AstraKeys-full.exe.sha256",
                    "size": len(payload),
                    "digest": f"sha256:{digest}",
                }
            }
        },
        "full",
    )
    worker.progress.connect(progress.append)
    worker.completed.connect(lambda *args: completed.append(args))

    worker.run()

    assert completed[0][0] is True
    assert Path(completed[0][1]).read_bytes() == payload
    assert completed[0][2:] == ("AstraKeys-full.exe", "")
    assert progress == [95, 96, 100]



def test_update_download_worker_maps_checksum_network_error_to_cancellation(
    tmp_path, monkeypatch
):
    payload = b"cancelled during checksum"
    cancel_event = __import__("threading").Event()
    monkeypatch.setattr(workers.sys, "argv", [str(tmp_path / "AstraKeys.exe")])

    def fake_download(_url, destination, **_kwargs):
        Path(destination).write_bytes(payload)
        return True, None

    def fail_checksum_request(*_args, **_kwargs):
        cancel_event.set()
        raise workers.requests.Timeout("checksum read timed out")

    monkeypatch.setattr(workers, "download_asset_to_file", fake_download)
    monkeypatch.setattr(workers.requests, "get", fail_checksum_request)

    completed = []
    worker = workers.UpdateDownloadWorker(
        {
            "variants": {
                "full": {
                    "filename": "AstraKeys-full.exe",
                    "url": "https://example.invalid/AstraKeys-full.exe",
                    "checksum_url": "https://example.invalid/AstraKeys-full.exe.sha256",
                    "size": len(payload),
                }
            }
        },
        "full",
        cancel_event=cancel_event,
    )
    worker.completed.connect(lambda *args: completed.append(args))

    worker.run()

    assert completed == [(False, "", "", "__cancelled__")]
    assert not list(tmp_path.glob(".*-update.exe"))


def test_update_download_worker_removes_file_after_checksum_failure(tmp_path, monkeypatch):
    payload = b"bad checksum"
    monkeypatch.setattr(workers.sys, "argv", [str(tmp_path / "AstraKeys.exe")])

    def fake_download(_url, destination, **_kwargs):
        Path(destination).write_bytes(payload)
        return True, None

    class ChecksumResponse:
        text = "malformed"

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

    monkeypatch.setattr(workers, "download_asset_to_file", fake_download)
    monkeypatch.setattr(workers.requests, "get", lambda *_a, **_k: ChecksumResponse())
    monkeypatch.setattr(workers, "parse_checksum_file", lambda *_a: "0" * 64)

    completed = []
    worker = workers.UpdateDownloadWorker(
        {
            "variants": {
                "lite": {
                    "filename": "AstraKeys-lite.exe",
                    "url": "https://github.com/sqeuka/AstraKeys/releases/download/v2.0/AstraKeys-lite.exe",
                    "checksum_url": "https://github.com/sqeuka/AstraKeys/releases/download/v2.0/AstraKeys-lite.exe.sha256",
                }
            }
        },
        "lite",
    )
    worker.completed.connect(lambda *args: completed.append(args))

    worker.run()

    assert completed[0][0] is False
    assert completed[0][1:3] == ("", "")
    assert "SHA-256" in completed[0][3]
    assert not list(tmp_path.glob(".*-update.exe"))
