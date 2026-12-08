"""Platform-level download, verification and replacement helpers."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
import time

import requests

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
UPDATE_HTTP_TIMEOUT = (5, 15)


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
        pause_event.wait(0.1)
    return cancel_event is None or not cancel_event.is_set()


def _wait_retry_delay(seconds, pause_event=None, cancel_event=None) -> bool:
    """Wait through a retry backoff while remaining pause/cancel responsive."""
    try:
        delay = max(0.0, float(seconds))
    except (TypeError, ValueError, OverflowError):
        return False
    if not delay < float("inf"):
        return False
    deadline = time.monotonic() + delay
    while True:
        if not wait_for_update_resume(pause_event, cancel_event):
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return True
        time.sleep(min(0.1, remaining))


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
            with requests.get(
                url,
                stream=True,
                timeout=UPDATE_HTTP_TIMEOUT,
            ) as response:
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
                    if not _wait_retry_delay(1, pause_event, cancel_event):
                        remove_partial()
                        return False, "__cancelled__"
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
                if not _wait_retry_delay(2, pause_event, cancel_event):
                    remove_partial()
                    return False, "__cancelled__"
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


def perform_replacement_and_restart(new_file, target_name, is_frozen):
    executable_path = sys.argv[0] if sys.argv else None
    if not is_self_update_supported(is_frozen, executable_path):
        raise RuntimeError(
            "Self-update is supported only in packaged EXE builds on Windows"
        )
    if not is_valid_update_target_name(target_name):
        raise RuntimeError("The update target filename is not a supported AstraKeys edition.")

    current_path = os.path.abspath(sys.argv[0])
    install_dir = os.path.dirname(current_path)
    current = os.path.basename(current_path)
    new_file_path = os.path.abspath(new_file)
    if os.path.normcase(os.path.dirname(new_file_path)) != os.path.normcase(install_dir):
        raise RuntimeError("Update file must be in the application directory")

    if current.casefold() not in {
        name.casefold() for name in UPDATE_EXECUTABLE_NAMES
    }:
        raise RuntimeError("The current executable filename is not supported for self-update.")

    backup = current + ".bak"
    new_name = os.path.basename(new_file_path)
    if not re.fullmatch(r"\.AstraKeys-(?:full|lite)-[0-9]+-update\.exe", new_name):
        raise RuntimeError("The temporary update filename is invalid.")
    if not os.path.isfile(new_file_path):
        raise RuntimeError("The temporary update file does not exist.")
    bat_path = os.path.join(install_dir, "update.bat")
    bat = f"""@echo off
setlocal
cd /d "%~dp0"
:wait_for_exit
tasklist /fi "IMAGENAME eq {current}" 2>nul | findstr /i /c:"{current}" >nul && (
  timeout /t 1 /nobreak >nul
  goto wait_for_exit
)
if exist "{backup}" del /f /q "{backup}" >nul 2>&1
if exist "{current}" move /y "{current}" "{backup}" >nul 2>&1
if exist "{new_name}" move /y "{new_name}" "{target_name}" >nul 2>&1
if exist "{target_name}" (
  start "" "{target_name}"
  del /f /q "{backup}" >nul 2>&1
) else (
  if exist "{backup}" (
    move /y "{backup}" "{current}" >nul 2>&1
    start "" "{current}"
  )
)
del /f /q "%~f0" >nul 2>&1
exit
"""
    with open(bat_path, "w", encoding="utf-8") as output:
        output.write(bat)
    try:
        os.startfile(bat_path)
    except (AttributeError, OSError):
        os.system(f'start "" "{bat_path}"')
    sys.exit(0)
