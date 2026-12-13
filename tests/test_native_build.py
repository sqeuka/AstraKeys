from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
import build_native


@pytest.mark.parametrize(
    ("system", "expected"),
    [
        ("Windows", "astrakeys_playback.dll"),
        ("Darwin", "libastrakeys_playback.dylib"),
        ("Linux", "libastrakeys_playback.so"),
    ],
)
def test_native_library_filename_is_platform_specific(system, expected):
    assert build_native.native_library_filename(system) == expected


def test_native_build_requires_cargo(tmp_path, monkeypatch):
    manifest = tmp_path / "native" / "playback" / "Cargo.toml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("[package]\nname = 'fixture'\n", encoding="utf-8")
    monkeypatch.setattr(build_native.shutil, "which", lambda _name: None)

    with pytest.raises(SystemExit, match="Rust/Cargo is required"):
        build_native.build_native_library(root=tmp_path)
