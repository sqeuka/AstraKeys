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



def test_compact_main_window_keeps_all_four_primary_sections():
    import inspect

    source = inspect.getsource(build_main_window)
    for section in (
        "navigation.converter",
        "navigation.autoplayer",
        "navigation.trainer",
        "navigation.editor",
    ):
        assert section in source

    assert "QtWidgets.QStackedWidget" in source
    assert "QtCore.Qt.Orientation.Horizontal" in source
    assert "setSizes([440, 660])" in source
    assert 'setProperty("role", "navigation")' in source
    assert 'setObjectName("navigation_button")' in source
    assert 'setObjectName("transport_panel")' in source
    assert 'setObjectName("playback_progress")' in source


def test_compact_player_keeps_add_edit_humanization_and_midi_controls():
    import inspect

    source = inspect.getsource(build_main_window)
    assert "songs.add_to_playlist" in source
    assert "self.add_song" in source
    assert "itemDoubleClicked.connect" in source
    assert "self.edit_notes_btn.clicked.connect(self.open_song_notes_editor)" in source
    assert "build_settings_tab(self, translate=translate)" in source
    assert "build_midi_tab(self, translate=translate)" in source
    assert "self.tabs.setVisible(False)" in source
