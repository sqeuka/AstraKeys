from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from string import Formatter

import AstraKeys
from astrakeys_ui import translations


def test_only_russian_and_english_languages_are_supported():
    assert AstraKeys.SUPPORTED_LANGS == ["ru", "en"]
    assert set(AstraKeys.LANG_LABELS) == {"ru", "en"}
    assert set(AstraKeys.LANGUAGES) == {"ru", "en"}


def test_russian_and_english_have_the_same_translation_keys_and_placeholders():
    russian = AstraKeys.LANGUAGES["ru"]
    english = AstraKeys.LANGUAGES["en"]

    assert set(russian) == set(english)
    for key in russian:
        ru_fields = {
            field for _, field, _, _ in Formatter().parse(russian[key]) if field
        }
        en_fields = {
            field for _, field, _, _ in Formatter().parse(english[key]) if field
        }
        assert ru_fields == en_fields, f"Placeholder mismatch for {key}"


def test_legacy_ukrainian_language_setting_falls_back_to_russian(tmp_path, monkeypatch):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({"lang": "uk"}), encoding="utf-8")
    monkeypatch.setattr(AstraKeys, "SETTINGS_FILE", str(settings_file))

    translator = AstraKeys.Translator()

    assert translator.lang == "ru"



def test_translation_allows_key_as_a_format_placeholder(monkeypatch):
    monkeypatch.setattr(AstraKeys.tr_obj, "tr", lambda _message_key: "Note {key}")

    assert AstraKeys.tr("editor.note_row", key="Q") == "Note Q"

def test_application_uses_the_dedicated_translation_catalog():
    assert AstraKeys.LANGUAGES is translations.LANGUAGES
    assert AstraKeys.SUPPORTED_LANGS is translations.SUPPORTED_LANGS
    assert AstraKeys.LANG_LABELS is translations.LANG_LABELS


def test_translation_catalog_import_does_not_load_application_or_qt():
    script = (
        "import sys; "
        "import astrakeys_ui.translations; "
        "assert 'AstraKeys' not in sys.modules; "
        "assert 'PyQt6' not in sys.modules"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    assert completed.stdout == ""
