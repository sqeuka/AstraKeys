from __future__ import annotations

import hashlib
import threading

import pytest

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


def test_update_batch_waits_for_current_pid_and_gui_ready_before_deleting_backups():
    script = updater.build_update_batch_script(
        install_dir=r"C:\\Program Files\\AstraKeys",
        temporary_dir=r"C:\\Users\\User\\AppData\\Local\\Temp",
        current_name="AstraKeys-full.exe",
        target_name="AstraKeys-full.exe",
        new_name=".AstraKeys-full-123-update.exe",
        backup_name="AstraKeys-full.exe.update-backup-123",
        target_backup_name="AstraKeys-full.exe.pre-update-123",
        ready_name="AstraKeys-update-ready-123.tmp",
        process_id=321,
    )

    assert 'set "CURRENT_PID=321"' in script
    assert 'PID eq %CURRENT_PID%' in script
    assert "goto abort_busy" in script
    assert "rem The original process never exited" in script
    assert "--update-ready-file" in script
    assert r'del /f /q "%UPDATE_TEMP_DIR%\%READY_FILE%"' in script
    assert "Require the new process to remain alive briefly" in script
    assert "tasklist /FI \"IMAGENAME eq %TARGET%\" " in script
    assert ":rollback_current" in script
    assert script.index(":wait_for_new_ready") < script.index(":commit_replacement")
    assert script.index(":commit_replacement") < script.index(
        r'del /f /q "%APP_DIR%\%BACKUP%"'
    )


def test_update_batch_validation_rejects_untrusted_target_and_paths():
    import pytest

    arguments = {
        "install_dir": r"C:\\app",
        "temporary_dir": r"C:\\temp",
        "current_name": "AstraKeys-full.exe",
        "target_name": "AstraKeys-full.exe",
        "new_name": ".AstraKeys-full-1-update.exe",
        "backup_name": "backup-1",
        "target_backup_name": "target-1",
        "ready_name": "ready-1",
        "process_id": 1,
    }
    invalid_target = {**arguments, "target_name": "../evil.exe"}
    with pytest.raises(ValueError, match="target filename"):
        updater.build_update_batch_script(**invalid_target)

    invalid_path = {**arguments, "install_dir": 'C:\\app" & calc & "'}
    with pytest.raises(ValueError, match="quotes or line breaks"):
        updater.build_update_batch_script(**invalid_path)

    invalid_pid = {**arguments, "process_id": -1}
    with pytest.raises(ValueError, match="process ID"):
        updater.build_update_batch_script(**invalid_pid)


def test_update_ready_marker_is_written_atomically(tmp_path):
    ready = tmp_path / "ready.marker"

    result = updater.write_update_ready_marker(ready)

    assert result == str(ready)
    assert ready.read_text(encoding="utf-8") == "AstraKeys GUI ready\n"
    assert not list(tmp_path.glob("*.tmp"))


def test_perform_replacement_creates_helper_in_temp_and_exits_after_launch(
    tmp_path, monkeypatch
):
    current = tmp_path / "AstraKeys-full.exe"
    current.write_bytes(b"old executable")
    temporary_dir = tmp_path / "temp"
    temporary_dir.mkdir()
    update_file = temporary_dir / ".AstraKeys-full-987-update.exe"
    update_file.write_bytes(b"verified new executable")

    monkeypatch.setattr(updater.sys, "argv", [str(current)])
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(temporary_dir))
    monkeypatch.setattr(updater, "_directory_is_writable", lambda _path: True)
    launched = []
    monkeypatch.setattr(
        updater.os, "startfile", lambda path: launched.append(path), raising=False
    )
    exited = []
    monkeypatch.setattr(updater.sys, "exit", lambda code: exited.append(code))

    updater.perform_replacement_and_restart(
        str(update_file),
        "AstraKeys-full.exe",
        True,
        platform_name="nt",
    )

    assert len(launched) == 1
    script_path = launched[0]
    assert script_path.startswith(str(temporary_dir))
    with open(script_path, encoding="utf-8") as script_file:
        script = script_file.read()
    assert "AstraKeys-full.exe.update-backup-" in script
    assert "--update-ready-file" in script
    assert "PID eq %CURRENT_PID%" in script
    assert exited == [0]


def test_self_update_rejects_switching_between_full_and_lite(tmp_path, monkeypatch):
    executable = tmp_path / "AstraKeys-full.exe"
    executable.write_bytes(b"old executable")
    temporary_dir = tmp_path / "temp"
    temporary_dir.mkdir()
    update_file = temporary_dir / ".AstraKeys-lite-123-update.exe"
    update_file.write_bytes(b"new lite executable")

    monkeypatch.setattr(updater.sys, "argv", [str(executable)])
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(temporary_dir))

    with pytest.raises(RuntimeError, match="keep the currently installed Full/Lite edition"):
        updater.perform_replacement_and_restart(
            str(update_file),
            "AstraKeys-lite.exe",
            True,
            platform_name="nt",
        )

    assert executable.read_bytes() == b"old executable"
    assert update_file.read_bytes() == b"new lite executable"
    assert not list(temporary_dir.glob("AstraKeys-update-*.bat"))


@pytest.mark.parametrize(
    "target_name,temporary_name",
    [
        ("AstraKeys-full.exe", ".AstraKeys-lite-123-update.exe"),
        ("AstraKeys-lite.exe", ".AstraKeys-full-123-update.exe"),
    ],
)
def test_update_batch_rejects_switching_installed_full_lite_edition():
    with pytest.raises(
        ValueError,
        match="keep the currently installed Full/Lite edition",
    ):
        updater.build_update_batch_script(
            install_dir=r"C:\\AstraKeys",
            temporary_dir=r"C:\\Users\\User\\AppData\\Local\\Temp",
            current_name="AstraKeys-full.exe",
            target_name="AstraKeys-lite.exe",
            new_name=".AstraKeys-lite-123-update.exe",
            backup_name="AstraKeys-full.exe.backup",
            target_backup_name="AstraKeys-lite.exe.old",
            ready_name="AstraKeys-ready.tmp",
            process_id=123,
        )


def test_update_batch_rejects_temporary_executable_from_other_edition(
    target_name, temporary_name
):
    with pytest.raises(ValueError, match="keep the currently installed Full/Lite edition"):
        updater.build_update_batch_script(
            install_dir=r"C:\\AstraKeys",
            temporary_dir=r"C:\\Users\\User\\AppData\\Local\\Temp",
            current_name=target_name,
            target_name=target_name,
            new_name=temporary_name,
            backup_name=f"{target_name}.backup",
            target_backup_name=f"{target_name}.old",
            ready_name="AstraKeys-ready.tmp",
            process_id=123,
        )


def test_self_update_rejects_lite_temp_asset_for_installed_full(tmp_path, monkeypatch):
    executable = tmp_path / "AstraKeys-full.exe"
    executable.write_bytes(b"old Full executable")
    temporary_dir = tmp_path / "temp"
    temporary_dir.mkdir()
    update_file = temporary_dir / ".AstraKeys-lite-987-update.exe"
    update_file.write_bytes(b"Lite executable")

    monkeypatch.setattr(updater.sys, "argv", [str(executable)])
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(temporary_dir))

    with pytest.raises(ValueError, match="does not match the target Full/Lite edition"):
        updater.perform_replacement_and_restart(
            str(update_file),
            "AstraKeys-full.exe",
            True,
            platform_name="nt",
        )

    assert executable.read_bytes() == b"old Full executable"
    assert update_file.read_bytes() == b"Lite executable"
    assert not list(temporary_dir.glob("AstraKeys-update-*.bat"))


def test_self_update_rejects_symlink_temporary_asset(tmp_path, monkeypatch):
    executable = tmp_path / "AstraKeys-full.exe"
    executable.write_bytes(b"old Full executable")
    temporary_dir = tmp_path / "temp"
    temporary_dir.mkdir()
    update_file = temporary_dir / ".AstraKeys-full-123-update.exe"
    update_file.write_bytes(b"verified new executable")

    monkeypatch.setattr(updater.sys, "argv", [str(executable)])
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(temporary_dir))
    monkeypatch.setattr(updater.os.path, "islink", lambda _path: True)

    with pytest.raises(RuntimeError, match="missing or is not a regular file"):
        updater.perform_replacement_and_restart(
            str(update_file),
            "AstraKeys-full.exe",
            True,
            platform_name="nt",
        )

    assert executable.read_bytes() == b"old Full executable"
    assert not list(temporary_dir.glob("AstraKeys-update-*.bat"))


def test_self_update_rejects_temporary_asset_over_the_configured_size_limit(
    tmp_path, monkeypatch
):
    executable = tmp_path / "AstraKeys-lite.exe"
    executable.write_bytes(b"old Lite executable")
    temporary_dir = tmp_path / "temp"
    temporary_dir.mkdir()
    update_file = temporary_dir / ".AstraKeys-lite-123-update.exe"
    update_file.write_bytes(b"new Lite executable")

    monkeypatch.setattr(updater.sys, "argv", [str(executable)])
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(temporary_dir))
    monkeypatch.setattr(
        updater.os.path,
        "getsize",
        lambda _path: updater.MAX_UPDATE_ASSET_BYTES + 1,
    )

    with pytest.raises(RuntimeError, match="invalid or excessive size"):
        updater.perform_replacement_and_restart(
            str(update_file),
            "AstraKeys-lite.exe",
            True,
            platform_name="nt",
        )

    assert executable.read_bytes() == b"old Lite executable"
    assert not list(temporary_dir.glob("AstraKeys-update-*.bat"))

