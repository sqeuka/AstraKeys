from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
_SPEC = importlib.util.spec_from_file_location(
    "astrakeys_build_unix", SCRIPTS_DIR / "build_unix.py"
)
assert _SPEC is not None and _SPEC.loader is not None
build_unix = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_unix)




def test_build_metadata_filename_handles_tar_gz_and_zip_archives(tmp_path, monkeypatch):
    monkeypatch.setattr(build_unix, "DIST_DIR", tmp_path)

    linux_archive = tmp_path / "AstraKeys-full-linux-x86_64.tar.gz"
    macos_archive = tmp_path / "AstraKeys-full-macos-arm64.zip"

    assert build_unix._build_info_path(linux_archive).name == (
        "AstraKeys-full-linux-x86_64-build.json"
    )
    assert build_unix._build_info_path(macos_archive).name == (
        "AstraKeys-full-macos-arm64-build.json"
    )


def test_64_bit_preflight_interprets_pointer_size_in_bytes():
    assert build_unix._supports_64bit_runtime(8) is True
    assert build_unix._supports_64bit_runtime(4) is False

def test_target_label_normalizes_supported_platform_architectures():
    assert build_unix._target_label("Darwin", "arm64") == "macos-arm64"
    assert build_unix._target_label("Darwin", "x86_64") == "macos-x86_64"
    assert build_unix._target_label("Linux", "aarch64") == "linux-arm64"
    assert build_unix._target_label("Linux", "amd64") == "linux-x86_64"


def test_target_label_rejects_unsupported_operating_system_and_architecture():
    try:
        build_unix._target_label("Windows", "AMD64")
    except SystemExit as exc:
        assert "supports macOS and Linux" in str(exc)
    else:
        raise AssertionError("Windows must continue using the Windows build script.")

    try:
        build_unix._target_label("Linux", "riscv64")
    except SystemExit as exc:
        assert "Unsupported build architecture" in str(exc)
    else:
        raise AssertionError("Unknown architectures must be rejected.")


def test_macos_command_uses_app_bundle_without_windows_options(tmp_path):
    command = build_unix._build_command(
        "full", "1.5.3", "Darwin", tmp_path
    )

    assert "--mode=app" in command
    assert "--enable-plugin=pyqt6" in command
    assert "--noinclude-qt-translations" in command
    assert "--macos-app-name=AstraKeys-full" in command
    assert "--noinclude-dlls=*.dll" in command
    assert "--noinclude-data-files=*.dll" in command
    assert not any("macos-app-mode" in option for option in command)
    assert not any("windows-" in option for option in command)
    assert "--include-package=astrakeys_app" not in command
    assert "--include-package=astrakeys_core" not in command
    assert "--include-package=astrakeys_platform" not in command
    assert "--include-package=astrakeys_ui" not in command
    assert "--include-package=mido" not in command
    assert "--include-package=pynput" in command
    assert "--include-module=mido.backends.rtmidi" not in command
    assert "--include-package=midiutil" not in command
    assert "--nofollow-import-to=mido*" in command
    assert "--nofollow-import-to=midiutil*" in command
    assert "--noinclude-data-files=*.debug.pak" in command
    assert "--noinclude-data-files=*qtwebengine_devtools_resources.pak" in command
    assert "--include-package-data=certifi" not in command


def test_linux_command_creates_desktop_entry_without_windows_options(tmp_path):
    command = build_unix._build_command(
        "full", "1.5.3", "Linux", tmp_path
    )

    assert "--mode=app" in command
    assert "--linux-app-console-mode=disable" in command
    assert "--noinclude-dlls=*.dll" in command
    assert "--noinclude-data-files=*.dll" in command
    assert not any("windows-" in option or "macos-" in option for option in command)
    assert "--include-package=astrakeys_platform" not in command


def test_lite_command_excludes_webengine_and_full_command_keeps_catalog(tmp_path, monkeypatch):
    full_command = build_unix._build_command(
        "full", "1.5.3", "Linux", tmp_path
    )
    lite_command = build_unix._build_command(
        "lite", "1.5.3", "Linux", tmp_path
    )

    assert not any("nofollow-import-to=PyQt6.QtWebEngine" in item for item in full_command)
    assert any("nofollow-import-to=PyQt6.QtWebEngine" in item for item in lite_command)
    assert "--output-filename=AstraKeys-full" in full_command
    assert "--output-filename=AstraKeys-lite" in lite_command


def test_linux_executable_resolution_accepts_nuitka_bin_suffix(tmp_path, monkeypatch):
    monkeypatch.setattr(build_unix, "DIST_DIR", tmp_path)
    executable = tmp_path / "AstraKeys-full.bin"
    executable.write_bytes(b"nuitka")
    executable.chmod(0o755)

    resolved, app_bundle = build_unix._find_executable("AstraKeys-full", "Linux")

    assert resolved == executable
    assert app_bundle is None


def test_macos_executable_resolution_uses_app_bundle_binary(tmp_path, monkeypatch):
    monkeypatch.setattr(build_unix, "DIST_DIR", tmp_path)
    app_bundle = tmp_path / "AstraKeys-full.app"
    executable_dir = app_bundle / "Contents" / "MacOS"
    executable_dir.mkdir(parents=True)
    executable = executable_dir / "AstraKeys-full"
    executable.write_bytes(b"nuitka")
    executable.chmod(0o755)

    resolved, bundle = build_unix._find_executable("AstraKeys-full", "Darwin")

    assert resolved == executable
    assert bundle == app_bundle



def test_macos_executable_resolution_normalizes_nuitka_default_bundle_name(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(build_unix, "DIST_DIR", tmp_path)
    generated_bundle = tmp_path / "AstraKeys.app"
    executable_dir = generated_bundle / "Contents" / "MacOS"
    executable_dir.mkdir(parents=True)
    executable = executable_dir / "AstraKeys-full"
    executable.write_bytes(b"nuitka")
    executable.chmod(0o755)

    resolved, bundle = build_unix._find_executable("AstraKeys-full", "Darwin")

    expected_bundle = tmp_path / "AstraKeys-full.app"
    assert resolved == expected_bundle / "Contents" / "MacOS" / "AstraKeys-full"
    assert bundle == expected_bundle
    assert resolved.is_file()
    assert not generated_bundle.exists()


def test_macos_executable_resolution_does_not_rename_unrelated_bundles(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(build_unix, "DIST_DIR", tmp_path)
    unrelated_bundle = tmp_path / "AstraKeys.app"
    unrelated_executable = unrelated_bundle / "Contents" / "MacOS" / "AstraKeys"
    unrelated_executable.parent.mkdir(parents=True)
    unrelated_executable.write_bytes(b"unrelated")
    unrelated_executable.chmod(0o755)

    try:
        build_unix._find_executable("AstraKeys-lite", "Darwin")
    except SystemExit as exc:
        assert "AstraKeys-lite" in str(exc)
    else:
        raise AssertionError("bundle without the requested edition binary must fail")

    assert unrelated_bundle.exists()



def test_packaged_smoke_test_runs_gui_and_requires_screenshot_evidence(
    tmp_path, monkeypatch
):
    executable = tmp_path / "AstraKeys-full"
    executable.write_bytes(b"packaged executable")
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    captured = {}
    monkeypatch.setattr(build_unix.platform, "system", lambda: "Linux")

    def fake_run(command, *, cwd, timeout, check, env=None):
        captured["command"] = command
        captured["env"] = env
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

    monkeypatch.setattr(build_unix.subprocess, "run", fake_run)
    report = build_unix._smoke_test(executable, "full", build_dir)

    assert report["ok"] is True
    assert "--self-test-gui" in captured["command"]
    assert "--self-test" not in captured["command"]
    screenshot_index = captured["command"].index("--self-test-screenshot-dir")
    assert Path(captured["command"][screenshot_index + 1]) == (
        build_dir / "gui-screenshots"
    )
    assert len(report["gui_screenshots"]) == 6
    assert captured["env"]["QT_QPA_PLATFORM"] == "offscreen"

def test_native_playback_library_is_bundled_for_unix_targets(tmp_path, monkeypatch):
    library = tmp_path / "libastrakeys_playback.so"
    library.write_bytes(b"native playback")
    monkeypatch.setattr(build_unix, "NATIVE_LIBRARY_DIR", tmp_path)

    command = build_unix._build_command("lite", "1.5.3", "Linux", tmp_path)

    assert (
        f"--include-data-files={library}=astrakeys_core/native/libastrakeys_playback.so"
        in command
    )

