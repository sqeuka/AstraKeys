from __future__ import annotations

import subprocess
import sys
from inspect import signature

from astrakeys_ui.main_window_builder import build_main_window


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


def test_main_window_builder_import_does_not_load_application_composition_root():
    script = (
        "import sys; "
        "import astrakeys_ui.main_window_builder; "
        "assert 'AstraKeys' not in sys.modules"
    )

    subprocess.run([sys.executable, "-c", script], check=True)
