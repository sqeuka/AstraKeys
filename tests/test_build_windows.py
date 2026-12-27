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

    assert "--include-package=astrakeys_app" not in command
    assert "--include-package=astrakeys_core" not in command
    assert "--include-package=astrakeys_platform" not in command
    assert "--include-package=astrakeys_ui" not in command
    assert "--include-package=pynput" not in command
    assert "--include-package=mido" not in command
    assert "--include-module=pynput.keyboard._win32" in command
    assert "--include-module=pynput.mouse._win32" in command
    assert "--include-module=mido.backends.rtmidi" not in command
    assert "--include-package=midiutil" not in command
    assert "--nofollow-import-to=mido*" in command
    assert "--nofollow-import-to=midiutil*" in command
    assert "--noinclude-data-files=*.debug.pak" in command
    assert "--noinclude-data-files=*qtwebengine_devtools_resources.pak" in command
    assert "--noinclude-qt-translations" in command
    assert "--include-package-data=certifi" not in command



def test_full_build_keeps_webengine_but_excludes_devtools_resources(tmp_path):
    command = build_windows._build_command(
        "full",
        "1.5.7",
        build_windows.EXPECTED_NUITKA,
        tmp_path,
        tmp_path / "AstraKeys-full.exe",
    )

    assert "--noinclude-data-files=*qtwebengine_devtools_resources.pak" in command
    assert not any(
        option.startswith("--nofollow-import-to=PyQt6.QtWebEngine")
        for option in command
    )


def test_packaged_smoke_test_runs_capability_and_gui_checks(tmp_path, monkeypatch):
    exe_file = tmp_path / "AstraKeys-full.exe"
    exe_file.write_bytes(b"MZ" + b"\\0" * (1024 * 1024))
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    captured = {}

    def fake_run(command, *, cwd, timeout, check):
        captured["command"] = command
        captured["timeout"] = timeout
        report_index = command.index("--self-test-report")
        report_path = Path(command[report_index + 1])
        report_path.write_text(
            json.dumps({
                "ok": True,
                "flavor": "full",
                "gui_startup": True,
                "gui_screenshots": [
                    "home.png",
                    "section-autoplayer.png",
                    "section-trainer.png",
                    "section-editor.png",
                    "section-converter.png",
                    "theme-original.png",
                ],
            }),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(build_windows.subprocess, "run", fake_run)
    report = build_windows._smoke_test(exe_file, "full", build_dir)

    assert report["ok"] is True
    assert "--self-test-gui" in captured["command"]
    assert "--self-test-report" in captured["command"]
    assert "--self-test-screenshot-dir" in captured["command"]
    assert captured["timeout"] == 240


def test_native_playback_library_is_bundled_when_staged(tmp_path, monkeypatch):
    library = tmp_path / "astrakeys_playback.dll"
    library.write_bytes(b"native playback")
    monkeypatch.setattr(build_windows, "NATIVE_LIBRARY_DIR", tmp_path)

    command = build_windows._build_command(
        "lite",
        "1.5.3",
        build_windows.EXPECTED_NUITKA,
        tmp_path,
        tmp_path / "AstraKeys-lite.exe",
    )

    assert (
        f"--include-data-files={library}=astrakeys_core/native/astrakeys_playback.dll"
        in command
    )

