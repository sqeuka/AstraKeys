from __future__ import annotations

from pathlib import Path

from astrakeys_converter import _settings_path


def test_converter_settings_use_the_shared_platform_data_directory(
    tmp_path: Path, monkeypatch
):
    target_dir = tmp_path / "Application Support" / "AstraKeys"
    monkeypatch.setattr("astrakeys_converter.user_data_dir", lambda: target_dir)

    assert _settings_path() == target_dir / "converter_settings.json"
