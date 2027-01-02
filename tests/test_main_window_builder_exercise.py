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
            stop_transport=lambda: self.calls.append("stop_transport"),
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

    def _cycle_theme(self):
        self.calls.append(("_cycle_theme",))

    def _open_custom_theme(self):
        self.calls.append(("_open_custom_theme",))

    def _apply_theme(self, theme_key):
        self.calls.append(("_apply_theme", (theme_key,), {}))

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

    assert host.root_view_stack.currentWidget() is host.home_page
    assert host.main_stack.count() == 4
    assert host.main_stack.currentIndex() == 0
    assert list(host.home_cards) == [
        "autoplayer", "trainer", "editor", "converter"
    ]
    assert host.home_title_label.text() == "AstraKeys"
    assert host.findChild(QtWidgets.QLabel, "app_title").isHidden()
    assert host.navigation_buttons == {}
    assert host.findChild(QtWidgets.QFrame, "main_navigation") is None
    assert host.findChild(QtWidgets.QFrame, "workspace_toolbar") is None
    assert host.findChild(QtWidgets.QLabel, "workspace_section_title") is None
    assert host.back_to_menu_btn.text() == "←"
    assert host.back_to_menu_btn.parentWidget().objectName() == "titlebar"
    assert host.back_to_menu_btn.isHidden()
    assert host.findChild(QtWidgets.QLabel, "app_title").text() == "AstraKeys"
    assert isinstance(host.theme_btn, QtWidgets.QToolButton)
    assert (
        host.theme_btn.popupMode()
        == QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
    )
    assert [action.text() for action in host.theme_btn.menu().actions()] == [
        "theme.gold", "theme.graphite", "theme.light"
    ]
    assert host.playlist_tabs.count() == 2
    assert host.shared_search_type.count() == 3
    assert host.lang_combo.count() == 2
    assert host.trainer_panel is not None
    assert host.composition_editor is not None
    assert host.main_splitter.count() == 2
    assert host.main_splitter.orientation() == QtCore.Qt.Orientation.Horizontal
    assert host.main_splitter.widget(0).objectName() == "playlist_panel"
    assert host.main_splitter.widget(1).widget().objectName() == "player_panel"
    assert host.calls[-2:] == ["configure_edition", ("section", "autoplayer")]
    for section, card in host.home_cards.items():
        assert card.minimumHeight() >= 126, section
        heading = card.findChild(QtWidgets.QLabel, "home_card_title")
        description = card.findChild(QtWidgets.QLabel, "home_card_description")
        assert heading is not None and heading.text(), section
        assert description is not None and description.text(), section


def test_home_cards_are_the_only_section_navigation():
    _app()
    host = BuilderHost()

    _build(host, flavor="lite")

    host.home_cards["autoplayer"].click()
    assert host.root_view_stack.currentWidget() is host.workspace_page

    host.back_to_menu_btn.click()
    assert host.root_view_stack.currentWidget() is host.home_page

    host.home_cards["trainer"].click()
    assert host.main_stack.currentIndex() == 1
    assert host.root_view_stack.currentWidget() is host.workspace_page
    assert not host.back_to_menu_btn.isHidden()

    host.back_to_menu_btn.click()
    host.home_cards["editor"].click()
    assert host.main_stack.currentIndex() == 2
    assert not host.publish_song_btn.isVisible()

    host.back_to_menu_btn.click()
    assert host.root_view_stack.currentWidget() is host.home_page
    host.home_cards["autoplayer"].click()
    assert host.root_view_stack.currentWidget() is host.workspace_page
    assert host.main_stack.currentIndex() == 0
    assert not host.findChild(QtWidgets.QLabel, "app_title").isHidden()
    assert host.back_to_menu_btn.text() == "←"

    host.back_to_menu_btn.click()
    assert host.root_view_stack.currentWidget() is host.home_page

    host.home_cards["trainer"].click()
    assert host.root_view_stack.currentWidget() is host.workspace_page
    assert host.main_stack.currentIndex() == 1
    assert not host.back_to_menu_btn.isHidden()

    host.back_to_menu_btn.click()
    assert host.root_view_stack.currentWidget() is host.home_page
    assert host.findChild(QtWidgets.QLabel, "app_title").isHidden()

    host.theme_menu_actions["graphite"].trigger()
    assert host.calls[-1] == ("_apply_theme", ("graphite",), {})
    host.theme_menu_actions["light"].trigger()
    assert host.calls[-1] == ("_apply_theme", ("light",), {})


def test_player_surface_hides_note_entry_until_requested_and_groups_extra_actions():
    _app()
    host = BuilderHost()

    _build(host, flavor="full")

    assert host.note_input_panel.isHidden()
    assert host.roblox_only_checkbox.isHidden()
    assert host.play_btn.text() == "▶ player.btn_play"
    assert host.play_btn.minimumWidth() >= 180
    assert host.target_status_label.objectName() == "target_status"
    assert host.playlist_manage_btn.menu() is host.playlist_actions_menu
    assert host.more_controls_btn.menu() is host.more_controls_menu
    assert [action.text() for action in host.more_controls_menu.actions()] == [
        "player.freeze_label",
        "player.next_song_tooltip",
        "player.next_mode_tooltip",
        "player.record_tooltip",
        "player.playback_tooltip",
    ]

    host.more_controls_menu.actions()[2].trigger()
    assert host.calls[-1][0] == "next_mode"

    host.note_input_toggle_btn.click()
    assert not host.note_input_panel.isHidden()
    host.note_input_toggle_btn.click()
    assert host.note_input_panel.isHidden()


def test_playlist_management_menu_runs_existing_actions_without_icon_grid():
    _app()
    host = BuilderHost()

    _build(host, flavor="lite")

    action_names = [action.text() for action in host.playlist_actions_menu.actions()]
    assert action_names == [
        "playlist.action_remove",
        "playlist.action_rename",
        "playlist.action_save",
        "playlist.action_load",
        "playlist.action_bulk",
    ]
    host.playlist_actions_menu.actions()[0].trigger()
    assert host.calls[-1][0] == "remove_song"



def test_trainer_exposes_one_primary_action_and_groups_secondary_tools():
    _app()
    host = BuilderHost()

    _build(host, flavor="full")

    assert host.trainer_record_btn.property("role") == "primary"
    assert host.trainer_record_btn.minimumWidth() >= 180
    assert host.trainer_more_btn.menu() is host.trainer_more_menu
    assert [action.text() for action in host.trainer_more_menu.actions()] == [
        "playlist.manage_recordings",
        "playlist.history",
        "playlist.overlay",
        "playlist.hotkeys",
    ]
    assert all(
        button.isHidden()
        for button in (
            host.manage_btn,
            host.history_btn,
            host.overlay_btn,
            host.hotkeys_btn,
        )
    )

    host.trainer_more_menu.actions()[0].trigger()
    assert host.calls[-1][0] == "load_and_play"



def test_roblox_only_output_toggle_is_visible_when_target_backend_exists():
    _app()
    host = BuilderHost()
    target_backend = SimpleNamespace(available=True)
    states = []
    host.bot.roblox_keyboard = target_backend
    host.bot.roblox_only_output = False
    host.bot.set_roblox_only_output = states.append

    _build(host, flavor="full")

    assert not host.roblox_only_checkbox.isHidden()
    assert host.roblox_only_checkbox.isChecked() is False
    host.roblox_only_checkbox.click()
    assert states == [True]
