from __future__ import annotations

from types import SimpleNamespace

from PyQt6 import QtCore, QtWidgets

from astrakeys_ui.main_window_builder import build_main_window


def _app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class BuilderHost(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self._i18n_widgets = {}
        self.calls = []
        self.bot = SimpleNamespace(
            playlist=[],
            keyboard_backend="fake-keyboard",
            mode=1,
            min_note_delay=0,
            max_note_delay=100,
            game_mistakes_enabled=False,
            game_mistake_percent=10,
            speed=1.0,
            auto_play_no_pedal=False,
            bpm=120,
            audio_enabled=False,
            midi_out_enabled=False,
            playing=False,
            is_playback=False,
            next_song=lambda: self.calls.append("next_song"),
            stop_playback=lambda: self.calls.append("stop_playback"),
            toggle_playback_pause=lambda: self.calls.append("pause"),
        )

    def _icon_btn(self, symbol, _key, *, size=28):
        button = QtWidgets.QPushButton(symbol)
        button.setFixedSize(size, size)
        return button

    def _tr_btn(self, key, parent=None):
        button = QtWidgets.QPushButton(key)
        if parent is not None:
            parent.addWidget(button)
        return button

    def _lbl(self, key, parent=None, *, obj_name=None, min_width=None):
        label = QtWidgets.QLabel(key)
        if obj_name:
            label.setObjectName(obj_name)
        if min_width is not None:
            label.setMinimumWidth(min_width)
        if parent is not None:
            parent.addWidget(label)
        return label

    def _tr_chk(self, key, parent=None):
        checkbox = QtWidgets.QCheckBox(key)
        if parent is not None:
            parent.addWidget(checkbox)
        return checkbox

    def _slider_row(self, parent, key, minimum, maximum, value, callback):
        row = QtWidgets.QHBoxLayout()
        label = self._lbl(key, row)
        slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(value)
        slider.valueChanged.connect(callback)
        row.addWidget(slider, 1)
        parent.addLayout(row)
        return slider, label

    def _fill_shared_search_types(self):
        self.shared_search_type.addItems(["All", "Name", "Author"])

    def _configure_edition_ui(self):
        self.calls.append("configure_edition")

    def set_main_section(self, section):
        self.calls.append(("section", section))
        indices = {"autoplayer": 0, "trainer": 1, "editor": 2, "converter": 3}
        self.main_stack.setCurrentIndex(indices[section])
        for name, button in self.navigation_buttons.items():
            button.setChecked(name == section)

    def __getattr__(self, name):
        if name.startswith("_"):
            return lambda *args, **kwargs: None
        return lambda *args, **kwargs: self.calls.append((name, args, kwargs))


def _build(host, *, flavor="full"):
    build_main_window(
        host,
        translate=lambda key, **values: key.format(**values) if values else key,
        translator=SimpleNamespace(lang="en"),
        supported_langs=["en", "ru"] if flavor == "full" else ["en"],
        lang_labels={"en": "English", "ru": "Русский"},
        bug_report_dialog=lambda *_args, **_kwargs: SimpleNamespace(exec=lambda: 0),
        log_viewer_dialog=lambda *_args, **_kwargs: SimpleNamespace(exec=lambda: 0),
        build_flavor=flavor,
    )


def test_build_main_window_constructs_all_sections_and_major_controls():
    _app()
    host = BuilderHost()

    _build(host)

    assert host.main_stack.count() == 4
    assert host.main_stack.currentIndex() == 0
    assert set(host.theme_menu_actions) == {"original", "graphite", "light"}
    assert host.theme_menu_actions["original"].isChecked()
    assert set(host.navigation_buttons) == {"converter", "autoplayer", "trainer", "editor"}
    assert host.navigation_buttons["autoplayer"].isChecked()
    assert host.playlist_tabs.count() == 2
    assert host.playlist_tabs.objectName() == "playlist_tabs"
    assert host.local_playlist_count is not None
    assert host.current_song_label.text() == "player.no_track"
    assert host.playback_progress_bar.value() == 0
    assert host.playback_progress_bar.maximum() == 100
    assert host.current_song_label.objectName() == "current_song_title"
    assert host.main_splitter.count() == 2
    assert not host.main_splitter.childrenCollapsible()
    assert host.play_btn.text() == "▶ player.btn_play"
    assert host.play_btn.minimumWidth() == 132
    assert host.shared_search_type.count() == 3
    assert host.lang_combo.count() == 2
    assert host.trainer_panel is not None
    assert host.composition_editor is not None
    assert host.main_splitter.count() == 2
    assert host.calls[-2:] == ["configure_edition", ("section", "autoplayer")]


def test_navigation_buttons_switch_the_main_stack_and_selected_state():
    _app()
    host = BuilderHost()

    _build(host, flavor="lite")

    host.navigation_buttons["trainer"].click()
    assert host.main_stack.currentIndex() == 1
    assert host.navigation_buttons["trainer"].isChecked()

    host.navigation_buttons["editor"].click()
    assert host.main_stack.currentIndex() == 2
    assert host.navigation_buttons["editor"].isChecked()
    assert not host.publish_song_btn.isVisible()
