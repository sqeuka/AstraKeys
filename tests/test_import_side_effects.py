from __future__ import annotations

import json
import os
import subprocess
import sys
import pathlib


REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _isolated_environment(tmp_path):
    environment = os.environ.copy()
    if sys.platform == "win32":
        data_root = tmp_path / "roaming"
        environment["APPDATA"] = str(data_root)
        expected_data_dir = data_root / "AstraKeys"
    elif sys.platform == "darwin":
        home = tmp_path / "home"
        environment["HOME"] = str(home)
        environment.pop("XDG_DATA_HOME", None)
        expected_data_dir = home / "Library" / "Application Support" / "AstraKeys"
    else:
        data_root = tmp_path / "xdg-data"
        environment["XDG_DATA_HOME"] = str(data_root)
        expected_data_dir = data_root / "AstraKeys"

    previous_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        value
        for value in (str(REPOSITORY_ROOT), previous_pythonpath)
        if value
    )
    environment.setdefault("QT_QPA_PLATFORM", "offscreen")
    return environment, expected_data_dir


def test_import_does_not_create_user_data_directory_or_log_file(tmp_path):
    environment, expected_data_dir = _isolated_environment(tmp_path)
    script = """
import json
import logging
from pathlib import Path
import AstraKeys

root_handlers = logging.getLogger().handlers
print(json.dumps({
    "data_dir": AstraKeys.APP_DATA_DIR,
    "log_file": AstraKeys.LOG_FILE,
    "data_exists": pathlib.Path(AstraKeys.APP_DATA_DIR).exists(),
    "log_exists": pathlib.Path(AstraKeys.LOG_FILE).exists(),
    "file_handlers": sum(
        isinstance(handler, logging.FileHandler) for handler in root_handlers
    ),
}))
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPOSITORY_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=90,
        check=True,
    )
    state = json.loads(completed.stdout.strip().splitlines()[-1])

    assert pathlib.Path(state["data_dir"]) == expected_data_dir
    assert pathlib.Path(state["log_file"]) == expected_data_dir / "astrakeys.log"
    assert state["data_exists"] is False
    assert state["log_exists"] is False
    assert state["file_handlers"] == 0


def test_version_command_does_not_initialize_user_data(tmp_path):
    environment, expected_data_dir = _isolated_environment(tmp_path)

    completed = subprocess.run(
        [sys.executable, "AstraKeys.py", "--version"],
        cwd=REPOSITORY_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=90,
        check=True,
    )

    assert completed.stdout.strip().startswith("AstraKeys v")
    assert not expected_data_dir.exists()
