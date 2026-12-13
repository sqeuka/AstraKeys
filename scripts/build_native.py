"""Build and stage the optional Rust playback library for AstraKeys."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def native_library_filename(system: str | None = None) -> str:
    """Return the shared-library filename for the current build host."""
    operating_system = system or platform.system()
    if operating_system == "Windows":
        return "astrakeys_playback.dll"
    if operating_system == "Darwin":
        return "libastrakeys_playback.dylib"
    if operating_system == "Linux":
        return "libastrakeys_playback.so"
    raise SystemExit(f"Unsupported Rust playback build platform: {operating_system!r}")


def build_native_library(root: Path = ROOT, cargo: str | None = None) -> Path:
    """Compile the Rust cdylib and copy it to the shared packaging directory."""
    root = Path(root).resolve()
    manifest = root / "native" / "playback" / "Cargo.toml"
    if not manifest.is_file():
        raise SystemExit(f"Rust playback crate was not found: {manifest}")

    cargo_executable = cargo or shutil.which("cargo")
    if not cargo_executable:
        raise SystemExit(
            "Rust/Cargo is required to build AstraKeys. Install the stable Rust toolchain."
        )

    target_dir = root / "build" / "cargo-target"
    output_dir = root / "build" / "native"
    output_dir.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["CARGO_TARGET_DIR"] = str(target_dir)

    command = [
        cargo_executable,
        "build",
        "--locked",
        "--manifest-path",
        str(manifest),
        "--release",
    ]
    subprocess.run(command, cwd=root, env=environment, check=True)

    filename = native_library_filename()
    source = target_dir / "release" / filename
    if not source.is_file():
        raise SystemExit(f"Cargo succeeded but the native library is missing: {source}")

    destination = output_dir / filename
    shutil.copy2(source, destination)
    print(f"Built Rust playback core: {destination} ({destination.stat().st_size:,} bytes)")
    return destination


def main() -> None:
    build_native_library()


if __name__ == "__main__":
    main()
