from __future__ import annotations

import subprocess
import sys
from inspect import signature

from astrakeys_ui.main_window_builder import build_main_window
from astrakeys_ui.settings_panels import build_midi_tab, build_settings_tab


def test_main_window_builder_receives_application_dependencies_explicitly():
    parameters = signature(build_main_window).parameters

    assert {
        "self",
        "translate",
        "translator",
        "supported_langs",
        "lang_labels",
        "bug_report_dialog",
        "log_viewer_dialog",
        "build_flavor",
    }.issubset(parameters)


def test_settings_screen_builders_receive_host_and_translation_explicitly():
    for builder in (build_settings_tab, build_midi_tab):
        parameters = signature(builder).parameters
        assert {"host", "translate"}.issubset(parameters)


def test_extracted_ui_builders_import_without_application_composition_root():
    script = (
        "import sys; "
        "import astrakeys_ui.main_window_builder; "
        "import astrakeys_ui.settings_panels; "
        "assert 'AstraKeys' not in sys.modules"
    )

    subprocess.run([sys.executable, "-c", script], check=True)
