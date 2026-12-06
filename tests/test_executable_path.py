from pathlib import Path

import pytest

from astrakeys_platform.executable import (
    expected_executable_filename,
    resolve_executable_path,
)


def test_resolve_executable_path_accepts_unix_binary_without_exe_suffix(tmp_path):
    binary = tmp_path / "AstraKeys-full"
    binary.write_bytes(b"native app")

    resolved = resolve_executable_path(
        [binary],
        tmp_path / "AstraKeys.py",
    )

    assert Path(resolved) == binary.resolve()


def test_resolve_executable_path_keeps_windows_exe_requirement(tmp_path):
    not_exe = tmp_path / "AstraKeys-full"
    not_exe.write_bytes(b"native app")
    windows_exe = tmp_path / "AstraKeys-full.exe"
    windows_exe.write_bytes(b"windows app")

    resolved = resolve_executable_path(
        [not_exe, windows_exe],
        tmp_path / "AstraKeys.py",
        windows=True,
    )

    assert Path(resolved) == windows_exe.resolve()


def test_resolve_executable_path_uses_fallback_when_no_candidate_exists(tmp_path):
    fallback = tmp_path / "AstraKeys.py"

    assert resolve_executable_path(
        [tmp_path / "missing"],
        fallback,
    ) == str(fallback.resolve())


@pytest.mark.parametrize(
    ("flavor", "windows", "expected"),
    [
        ("full", False, "AstraKeys-full"),
        ("lite", False, "AstraKeys-lite"),
        ("full", True, "AstraKeys-full.exe"),
        ("lite", True, "AstraKeys-lite.exe"),
    ],
)
def test_expected_executable_filename_is_platform_aware(flavor, windows, expected):
    assert expected_executable_filename(flavor, windows=windows) == expected


def test_expected_executable_filename_rejects_unknown_flavor():
    with pytest.raises(ValueError):
        expected_executable_filename("demo")
