"""Compact, deterministic metadata formatting for the application status strip."""

from __future__ import annotations


def build_status_metadata(
    *,
    mode: str,
    transpose: int,
    speed: float,
    auto_mode: str,
    compact: bool = False,
) -> str:
    """Format secondary player state without creating multiple noisy labels."""
    transpose_value = int(transpose)
    if compact:
        return f"TR {transpose_value:+d}"

    try:
        speed_value = float(speed)
    except (TypeError, ValueError):
        speed_value = 1.0

    mode_text = str(mode or "").strip()
    auto_text = str(auto_mode or "").strip()
    parts = []
    if mode_text:
        parts.append(mode_text)
    parts.append(f"TR {transpose_value:+d}")
    parts.append(f"{speed_value:.2f}×")
    if auto_text:
        parts.append(auto_text)
    return " · ".join(parts)
