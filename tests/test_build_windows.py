from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
_SPEC = importlib.util.spec_from_file_location(
    "astrakeys_build_windows", SCRIPTS_DIR / "build_windows.py"
)
assert _SPEC is not None and _SPEC.loader is not None
build_windows = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_windows)


def test_icon_is_used_when_file_is_under_the_limit(tmp_path):
    icon = tmp_path / "small.ico"
    icon.write_bytes(b"small icon")

    assert build_windows.icon_option(icon) == [
        f"--windows-icon-from-ico={icon}"
    ]


def test_icon_is_skipped_when_file_exceeds_twenty_megabytes(tmp_path):
    icon = tmp_path / "large.ico"
    with icon.open("wb") as stream:
        stream.truncate(build_windows.MAX_ICON_BYTES + 1)

    assert build_windows.icon_option(icon) == []


def test_missing_icon_does_not_break_packaging(tmp_path):
    assert build_windows.icon_option(tmp_path / "missing.ico") == []


def test_repository_icon_is_within_the_configured_limit():
    assert Path(build_windows.ICON_FILE).stat().st_size <= build_windows.MAX_ICON_BYTES



def test_nuitka_command_includes_the_application_services_package(tmp_path):
    exe_file = tmp_path / "AstraKeys-lite.exe"

    command = build_windows._build_command(
        "lite",
        "1.5.3",
        build_windows.EXPECTED_NUITKA,
        tmp_path,
        exe_file,
    )

    assert "--include-package=astrakeys_app" in command



def test_packaged_smoke_test_runs_real_gui_startup_mode(tmp_path, monkeypatch):
    exe_file = tmp_path / "AstraKeys-full.exe"
    exe_file.write_bytes(b"MZ" + b"\\0" * (1024 * 1024))
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    captured = {}

    def fake_run(command, *, cwd, timeout, check):
        captured["command"] = command
        report_index = command.index("--self-test-report")
        report_path = Path(command[report_index + 1])
        screenshot_index = command.index("--self-test-screenshot-dir")
        screenshot_dir = Path(command[screenshot_index + 1])
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        screenshot_names = [f"full-screen-{index}.png" for index in range(6)]
        for name in screenshot_names:
            (screenshot_dir / name).write_bytes(b"\x89PNG\r\n\x1a\n" + b"test")
        report_path.write_text(
            json.dumps({
                "ok": True,
                "flavor": "full",
                "gui_screenshots": screenshot_names,
            }),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(build_windows.subprocess, "run", fake_run)

    report = build_windows._smoke_test(exe_file, "full", build_dir)

    assert report["ok"] is True
    assert "--self-test-gui" in captured["command"]
    assert "--self-test" not in captured["command"]
    screenshot_index = captured["command"].index("--self-test-screenshot-dir")
    assert Path(captured["command"][screenshot_index + 1]) == (
        build_dir / "gui-screenshots"
    )
    assert len(report["gui_screenshots"]) == 6
