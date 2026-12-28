"""Platform-level download, verification and replacement helpers."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
import tempfile
import time

from astrakeys_core import http as requests
from astrakeys_core.update_manager import (
    FLAVORS,
    MAX_UPDATE_ASSET_BYTES,
    asset_names,
)

logger = logging.getLogger(__name__)

UPDATE_TARGET_NAMES = frozenset(
    asset_names(flavor)["executable"] for flavor in FLAVORS
)
UPDATE_EXECUTABLE_NAMES = frozenset({"AstraKeys.exe", *UPDATE_TARGET_NAMES})


def is_valid_update_target_name(target_name: object) -> bool:
    """Return whether a release target is one of the known Windows edition EXEs."""
    return isinstance(target_name, str) and target_name in UPDATE_TARGET_NAMES


def is_self_update_supported(
    is_packaged: bool,
    executable_path: str | os.PathLike[str] | None,
    *,
    platform_name: str | None = None,
) -> bool:
    """Return whether this process can safely replace its own Windows EXE."""
    if not is_packaged or (os.name if platform_name is None else platform_name) != "nt":
        return False
    try:
        executable_name = os.path.basename(os.fspath(executable_path)).casefold()
    except (TypeError, ValueError):
        return False
    return executable_name in {name.casefold() for name in UPDATE_EXECUTABLE_NAMES}


def wait_for_update_resume(pause_event=None, cancel_event=None):
    """Wait for an updater pause to clear; return False when cancelled."""
    while pause_event is not None and not pause_event.is_set():
        if cancel_event is not None and cancel_event.is_set():
            return False
        time.sleep(0.1)
    return cancel_event is None or not cancel_event.is_set()


def download_asset_to_file(
    url,
    dest,
    progress_callback=None,
    chunk_size=65536,
    max_retries=3,
    pause_event=None,
    cancel_event=None,
    expected_size=None,
):
    """Download one release asset with strict byte limits and cleanup."""
    try:
        expected_size = int(expected_size) if expected_size is not None else None
    except (TypeError, ValueError):
        return False, "Invalid expected update size."
    if expected_size is not None and not 0 < expected_size <= MAX_UPDATE_ASSET_BYTES:
        return False, "Update size is outside the allowed limit."

    byte_limit = expected_size or MAX_UPDATE_ASSET_BYTES

    def remove_partial():
        try:
            os.remove(dest)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("Could not remove partial update file: %s", dest)

    for attempt in range(max_retries):
        try:
            if not wait_for_update_resume(pause_event, cancel_event):
                remove_partial()
                return False, "__cancelled__"
            with requests.get(url, stream=True, timeout=30) as response:
                response.raise_for_status()
                raw_length = response.headers.get("content-length")
                try:
                    declared_size = int(raw_length) if raw_length else None
                except (TypeError, ValueError) as exc:
                    raise RuntimeError("The update server returned an invalid Content-Length.") from exc

                if declared_size is not None and declared_size <= 0:
                    raise RuntimeError("The update server returned an invalid Content-Length.")
                if (
                    expected_size is not None
                    and declared_size is not None
                    and declared_size != expected_size
                ):
                    raise RuntimeError(
                            f"Update size mismatch: server declared {declared_size} "
                            f"bytes, release metadata declares {expected_size}."
                        )
                total = expected_size or declared_size
                written = 0
                cancelled = False
                with open(dest, "wb") as target:
                    for chunk in response.iter_content(chunk_size):
                        if not wait_for_update_resume(pause_event, cancel_event):
                            cancelled = True
                            break
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > byte_limit:
                            raise RuntimeError("The downloaded update exceeds its allowed size.")
                        target.write(chunk)
                        if progress_callback and total:
                            progress_callback(min(100, int(written * 100 // total)))

                if cancelled or (
                    cancel_event is not None and cancel_event.is_set()
                ):
                    remove_partial()
                    return False, "__cancelled__"

                if expected_size is not None and written != expected_size:
                    size_error = (
                        f"Downloaded {written} bytes, expected {expected_size}."
                    )
                elif declared_size is not None and written != declared_size:
                    size_error = (
                        f"Downloaded {written} bytes, server declared {declared_size}."
                    )
                else:
                    size_error = None

                if size_error is None:
                    if progress_callback:
                        progress_callback(100)
                    return True, None

                if attempt < max_retries - 1:
                    remove_partial()
                    time.sleep(1)
                    continue
                remove_partial()
                return False, size_error
        except (
            requests.RequestException,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as exc:
            if cancel_event is not None and cancel_event.is_set():
                remove_partial()
                return False, "__cancelled__"
            if attempt < max_retries - 1:
                remove_partial()
                time.sleep(2)
            else:
                remove_partial()
                return False, str(exc)
    remove_partial()
    return False, "Retries exceeded"


def sha256_file(path, pause_event=None, cancel_event=None):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while True:
            if not wait_for_update_resume(pause_event, cancel_event):
                raise RuntimeError("__cancelled__")
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def write_update_ready_marker(path: str | os.PathLike[str]) -> str:
    """Atomically signal that the replacement executable has shown its GUI."""
    target = os.path.abspath(os.fspath(path))
    directory = os.path.dirname(target)
    os.makedirs(directory, exist_ok=True)
    temporary = f"{target}.{os.getpid()}.tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as marker:
            marker.write("AstraKeys GUI ready\n")
            marker.flush()
            os.fsync(marker.fileno())
        os.replace(temporary, target)
    except OSError:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
    return target


def _batch_assignment(value: str) -> str:
    """Escape a trusted filesystem value for a quoted cmd.exe set statement."""
    if any(character in value for character in ('"', "\r", "\n")):
        raise ValueError("Update paths cannot contain quotes or line breaks.")
    return value.replace("%", "%%")


def build_update_batch_script(
    *,
    install_dir: str,
    temporary_dir: str,
    current_name: str,
    target_name: str,
    new_name: str,
    backup_name: str,
    target_backup_name: str,
    ready_name: str,
    process_id: int,
) -> str:
    """Render a bounded, rollback-capable Windows replacement script."""
    if current_name.casefold() not in {
        name.casefold() for name in UPDATE_EXECUTABLE_NAMES
    }:
        raise ValueError("The current executable filename is not supported.")
    if not is_valid_update_target_name(target_name):
        raise ValueError("The update target filename is not supported.")
    normalized_current = current_name.casefold()
    normalized_target = target_name.casefold()
    if (
        normalized_current in {name.casefold() for name in UPDATE_TARGET_NAMES}
        and normalized_current != normalized_target
    ):
        raise ValueError(
            "AstraKeys updates must keep the currently installed Full/Lite edition."
        )
    expected_flavor = (
        "full"
        if target_name.casefold() == "astrakeys-full.exe"
        else "lite"
    )
    if not re.fullmatch(
        rf"\.AstraKeys-{expected_flavor}-[0-9]+-update\.exe",
        new_name,
        re.IGNORECASE,
    ):
        raise ValueError(
            "AstraKeys updates must keep the currently installed Full/Lite edition; "
            "the temporary filename does not match the target."
        )
    for name in (backup_name, target_backup_name, ready_name):
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            raise ValueError("An update transaction filename is invalid.")
    if not isinstance(process_id, int) or process_id <= 0:
        raise ValueError("The updater process ID is invalid.")

    app_dir = _batch_assignment(os.path.abspath(install_dir))
    temp_dir = _batch_assignment(os.path.abspath(temporary_dir))
    return f"""@echo off
setlocal EnableExtensions
set "APP_DIR={app_dir}"
set "UPDATE_TEMP_DIR={temp_dir}"
set "CURRENT={current_name}"
set "CURRENT_PID={process_id}"
set "TARGET={target_name}"
set "NEW_FILE={new_name}"
set "BACKUP={backup_name}"
set "TARGET_BACKUP={target_backup_name}"
set "READY_FILE={ready_name}"
set "WAIT_COUNT=0"
cd /d "%APP_DIR%"

:wait_for_current_exit
tasklist /FI "PID eq %CURRENT_PID%" /FI "IMAGENAME eq %CURRENT%" 2>nul | findstr /I /C:"%CURRENT%" >nul
if errorlevel 1 goto prepare_replacement
set /a WAIT_COUNT+=1
if %WAIT_COUNT% GEQ 60 goto abort_busy
timeout /t 1 /nobreak >nul
goto wait_for_current_exit

:prepare_replacement
if /I not "%CURRENT%"=="%TARGET%" if exist "%APP_DIR%\\%TARGET%" (
  move /y "%APP_DIR%\\%TARGET%" "%APP_DIR%\\%TARGET_BACKUP%" >nul
  if errorlevel 1 goto abort_without_changes
)
if not exist "%APP_DIR%\\%CURRENT%" goto restore_previous_target
move /y "%APP_DIR%\\%CURRENT%" "%APP_DIR%\\%BACKUP%" >nul
if errorlevel 1 goto restore_previous_target
if not exist "%APP_DIR%\\%BACKUP%" goto restore_previous_target
if not exist "%UPDATE_TEMP_DIR%\\%NEW_FILE%" goto rollback_current
move /y "%UPDATE_TEMP_DIR%\\%NEW_FILE%" "%APP_DIR%\\%TARGET%" >nul
if errorlevel 1 goto rollback_current
if not exist "%APP_DIR%\\%TARGET%" goto rollback_current
if exist "%UPDATE_TEMP_DIR%\\%READY_FILE%" del /f /q "%UPDATE_TEMP_DIR%\\%READY_FILE%" >nul 2>&1

start "" "%APP_DIR%\\%TARGET%" --update-ready-file "%UPDATE_TEMP_DIR%\\%READY_FILE%"
set "READY_WAIT=0"

:wait_for_new_ready
if exist "%UPDATE_TEMP_DIR%\\%READY_FILE%" goto commit_replacement
tasklist /FI "IMAGENAME eq %TARGET%" 2>nul | findstr /I /C:"%TARGET%" >nul
if errorlevel 1 goto rollback_current
set /a READY_WAIT+=1
if %READY_WAIT% GEQ 45 goto rollback_current
timeout /t 1 /nobreak >nul
goto wait_for_new_ready

:commit_replacement
rem Require the new process to remain alive briefly after the GUI-ready marker.
timeout /t 2 /nobreak >nul
tasklist /FI "IMAGENAME eq %TARGET%" 2>nul | findstr /I /C:"%TARGET%" >nul
if errorlevel 1 goto rollback_current
if exist "%APP_DIR%\\%BACKUP%" del /f /q "%APP_DIR%\\%BACKUP%" >nul 2>&1
if exist "%APP_DIR%\\%TARGET_BACKUP%" del /f /q "%APP_DIR%\\%TARGET_BACKUP%" >nul 2>&1
goto cleanup

:rollback_current
taskkill /IM "%TARGET%" /F >nul 2>&1
if exist "%APP_DIR%\\%TARGET%" del /f /q "%APP_DIR%\\%TARGET%" >nul 2>&1
if exist "%APP_DIR%\\%BACKUP%" move /y "%APP_DIR%\\%BACKUP%" "%APP_DIR%\\%CURRENT%" >nul
goto restore_previous_target

:restore_previous_target
if exist "%APP_DIR%\\%TARGET_BACKUP%" move /y "%APP_DIR%\\%TARGET_BACKUP%" "%APP_DIR%\\%TARGET%" >nul
if exist "%APP_DIR%\\%CURRENT%" start "" "%APP_DIR%\\%CURRENT%"
goto cleanup

:abort_without_changes
if exist "%APP_DIR%\\%TARGET_BACKUP%" move /y "%APP_DIR%\\%TARGET_BACKUP%" "%APP_DIR%\\%TARGET%" >nul
if exist "%APP_DIR%\\%CURRENT%" start "" "%APP_DIR%\\%CURRENT%"
goto cleanup

:abort_busy
rem The original process never exited; leave it running and abandon this update.
goto cleanup

:cleanup
if exist "%UPDATE_TEMP_DIR%\\%READY_FILE%" del /f /q "%UPDATE_TEMP_DIR%\\%READY_FILE%" >nul 2>&1
if exist "%UPDATE_TEMP_DIR%\\%NEW_FILE%" del /f /q "%UPDATE_TEMP_DIR%\\%NEW_FILE%" >nul 2>&1
del /f /q "%~f0" >nul 2>&1
exit /b 0
"""


def _directory_is_writable(directory: str) -> bool:
    """Probe install-directory write access without touching application files."""
    descriptor = None
    probe_path = None
    try:
        descriptor, probe_path = tempfile.mkstemp(
            prefix=".astrakeys-write-test-",
            dir=directory,
        )
        os.close(descriptor)
        descriptor = None
        os.remove(probe_path)
        return True
    except OSError:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if probe_path:
            try:
                os.remove(probe_path)
            except OSError:
                pass
        return False


def _launch_update_script(script_path: str, install_dir: str, *, elevated: bool) -> None:
    """Launch the updater normally, requesting UAC only for protected install folders."""
    if not elevated:
        try:
            os.startfile(script_path)
            return
        except (AttributeError, OSError) as exc:
            logger.warning("Normal update-script launch failed; requesting elevation: %s", exc)

    try:
        import ctypes

        result = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            script_path,
            None,
            install_dir,
            1,
        )
    except Exception as exc:
        raise RuntimeError(f"Could not launch the Windows update helper: {exc}") from exc
    if int(result) <= 32:
        raise RuntimeError(
            "Windows could not start the update helper. The update was not installed."
        )


def perform_replacement_and_restart(
    new_file,
    target_name,
    is_frozen,
    *,
    platform_name: str | None = None,
):
    """Replace the running Windows EXE and roll back unless the new GUI is ready."""
    executable_path = sys.argv[0] if sys.argv else None
    platform = os.name if platform_name is None else platform_name
    if not is_self_update_supported(
        is_frozen, executable_path, platform_name=platform
    ):
        raise RuntimeError(
            "Self-update is supported only in packaged EXE builds on Windows"
        )
    if not is_valid_update_target_name(target_name):
        raise RuntimeError("The update target filename is not a supported AstraKeys edition.")

    current_path = os.path.abspath(os.fspath(executable_path))
    install_dir = os.path.dirname(current_path)
    current = os.path.basename(current_path)
    new_file_path = os.path.abspath(os.fspath(new_file))
    temporary_dir = os.path.abspath(tempfile.gettempdir())
    if os.path.normcase(os.path.dirname(new_file_path)) != os.path.normcase(temporary_dir):
        raise RuntimeError("The verified update file must be stored in the Windows temporary directory.")

    if current.casefold() not in {
        name.casefold() for name in UPDATE_EXECUTABLE_NAMES
    }:
        raise RuntimeError("The current executable filename is not supported for self-update.")
    if current.casefold() != target_name.casefold():
        raise RuntimeError(
            "AstraKeys updates must keep the currently installed Full/Lite edition."
        )

    new_name = os.path.basename(new_file_path)
    process_id = os.getpid()
    backup_name = f"{current}.update-backup-{process_id}"
    target_backup_name = f"{target_name}.pre-update-{process_id}"
    ready_name = f"AstraKeys-update-ready-{process_id}.tmp"
    script_name = f"AstraKeys-update-{process_id}.bat"
    script_path = os.path.join(temporary_dir, script_name)

    if os.path.islink(new_file_path) or not os.path.isfile(new_file_path):
        raise RuntimeError("The temporary update file is missing or is not a regular file.")
    try:
        temporary_size = os.path.getsize(new_file_path)
    except OSError as exc:
        raise RuntimeError("The temporary update file cannot be inspected safely.") from exc
    if not 0 < temporary_size <= MAX_UPDATE_ASSET_BYTES:
        raise RuntimeError("The temporary update file has an invalid or excessive size.")

    script = build_update_batch_script(
        install_dir=install_dir,
        temporary_dir=temporary_dir,
        current_name=current,
        target_name=target_name,
        new_name=new_name,
        backup_name=backup_name,
        target_backup_name=target_backup_name,
        ready_name=ready_name,
        process_id=process_id,
    )
    try:
        with open(script_path, "w", encoding="utf-8", newline="\r\n") as output:
            output.write(script)
        _launch_update_script(
            script_path,
            install_dir,
            elevated=not _directory_is_writable(install_dir),
        )
    except Exception:
        try:
            os.remove(script_path)
        except OSError:
            pass
        raise

    sys.exit(0)
