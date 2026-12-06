"""Helpers for resolving frozen application executables."""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path


def resolve_executable_path(
    candidates: Iterable[str | os.PathLike[str] | None],
    fallback: str | os.PathLike[str],
    *,
    windows: bool = False,
) -> str:
    """Return the first existing packaged executable, or the source fallback.

    Nuitka app-mode binaries on Linux and macOS have no .exe suffix.
    Windows retains its executable suffix check to avoid returning an unrelated
    interpreter binary when a frozen launcher cannot be resolved.
    """
    for candidate in candidates:
        if candidate is None or not os.fspath(candidate):
            continue
        path = Path(candidate).expanduser().resolve()
        if windows and path.suffix.casefold() != ".exe":
            continue
        if path.is_file():
            return str(path)

    return str(Path(fallback).expanduser().resolve())


def expected_executable_filename(flavor: str, *, windows: bool = False) -> str:
    """Return the packaged binary name for one edition and platform."""
    if flavor not in {"full", "lite"}:
        raise ValueError(f"Unknown AstraKeys build edition: {flavor!r}")
    suffix = ".exe" if windows else ""
    return f"AstraKeys-{flavor}{suffix}"
