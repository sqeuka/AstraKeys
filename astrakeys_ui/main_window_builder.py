"""Build the compact, section-based AstraKeys desktop interface."""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from .composition_editor import CompositionEditorWidget
from .settings_panels import build_midi_tab, build_settings_tab
from .theme_engine import get_current_theme_key
from .trainer import TrainerPanel
from .widgets import HoverButton


def build_main_window(
    self,
    *,
    translate,
    translator,
    supported_langs,
    lang_labels,
    bug_report_dialog,
    log_viewer_dialog,
    build_flavor: str,
) -> None:
    """Construct the main window while keeping application logic on the host."""
    root = QtWidgets.QVBoxLayout(self)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(0)

    titlebar = QtWidgets.QFrame()
    titlebar.setObjectName("titlebar")
    titlebar.setFixedHeight(52)
    title_layout = QtWidgets.QHBoxLayout(titlebar)
    title_layout.setContentsMargins(18, 0, 16, 0)
    title_layout.setSpacing(10)

    title = QtWidgets.QLabel("AstraKeys")
    title.setObjectName("app_title")
    title_layout.addWidget(title)
    title_layout.addStretch()

    self.theme_btn = self._icon_btn("◐", "titlebar.theme_tooltip", size=28)
    theme_menu = QtWidgets.QMenu(self.theme_btn)
    self.theme_menu_actions = {}
    for theme_key in ("original", "graphite", "light"):
        translation_key = "theme." + theme_key
        action = theme_menu.addAction(translate(translation_key))
        action.setCheckable(True)
        action.setChecked(theme_key == get_current_theme_key())
        action.triggered.connect(
            lambda _checked=False, target=theme_key: self._animate_theme(target)
        )
        self.theme_menu_actions[theme_key] = action
        self._i18n_widgets.setdefault(translation_key, []).append(
            ("text", action)
        )
    title_layout.addWidget(self.theme_btn)

    self.lang_combo = QtWidgets.QComboBox()
    for code in supported_langs:
        self.lang_combo.addItem(lang_labels[code], code)
    self.lang_combo.setCurrentIndex(supported_langs.index(translator.lang))
    self.lang_combo.setFixedWidth(88)
    self.lang_combo.setToolTip(translate("titlebar.lang_tooltip"))
    self.lang_combo.currentIndexChanged.connect(self._change_lang)
    title_layout.addWidget(self.lang_combo)

    self.more_btn = self._icon_btn("⋯", "titlebar.more_tooltip", size=28)
    more_menu = QtWidgets.QMenu(self.more_btn)
    bug_report_action = more_menu.addAction(translate("bug.report"))
    bug_report_action.triggered.connect(
        lambda _checked=False: bug_report_dialog(
            self, keyboard_backend=self.bot.keyboard_backend
        ).exec()
    )
    log_action = more_menu.addAction(translate("titlebar.log_tooltip"))
    log_action.triggered.connect(
        lambda _checked=False: log_viewer_dialog(self).exec()
    )
    more_menu.addSeparator()
    about_action = more_menu.addAction(translate("titlebar.about_tooltip"))
    about_action.triggered.connect(
        lambda _checked=False: self.show_about()
    )
    self._i18n_widgets.setdefault("bug.report", []).append(
        ("text", bug_report_action)
    )
    self._i18n_widgets.setdefault("titlebar.log_tooltip", []).append(
        ("text", log_action)
    )
    self._i18n_widgets.setdefault("titlebar.about_tooltip", []).append(
        ("text", about_action)
    )
    self.more_menu_actions = {
        "bug": bug_report_action,
        "log": log_action,
        "about": about_action,
    }
    self.more_btn.setMenu(more_menu)
    title_layout.addWidget(self.more_btn)
    root.addWidget(titlebar)

    accent = QtWidgets.QFrame()
    accent.setObjectName("accent_line")
    accent.setFixedHeight(1)
    root.addWidget(accent)

    navigation = QtWidgets.QFrame()
    navigation.setObjectName("navigation_bar")
    navigation_layout = QtWidgets.QHBoxLayout(navigation)
    navigation_layout.setContentsMargins(18, 8, 18, 8)
    navigation_layout.setSpacing(7)

    self.main_stack = QtWidgets.QStackedWidget()
    self.navigation_buttons = {}

    def add_navigation_button(section: str, key: str):
        button = self._tr_btn(key)
        button.setCheckable(True)
        button.setObjectName("navigation_button")
        button.setProperty("role", "navigation")
        button.setMinimumHeight(38)
        button.setMaximumHeight(42)
        button.clicked.connect(
            lambda _checked=False, target=section: self.set_main_section(target)
        )
        self.navigation_buttons[section] = button
        navigation_layout.addWidget(button, 1)
        return button

    # Keep the requested order in the primary navigation.
    self.converter_nav_btn = add_navigation_button(
        "converter", "navigation.converter"
    )
    self.autoplayer_nav_btn = add_navigation_button(
        "autoplayer", "navigation.autoplayer"
    )
    self.trainer_nav_btn = add_navigation_button(
        "trainer", "navigation.trainer"
    )
    self.editor_nav_btn = add_navigation_button(
        "editor", "navigation.editor"
    )
    root.addWidget(navigation)

    # ── Autoplayer ──────────────────────────────────────────────────
    autoplay_page = QtWidgets.QWidget()
    autoplay_layout = QtWidgets.QVBoxLayout(autoplay_page)
    autoplay_layout.setContentsMargins(16, 14, 16, 14)
    autoplay_layout.setSpacing(12)

    self.main_splitter = QtWidgets.QSplitter(
        QtCore.Qt.Orientation.Horizontal, autoplay_page
    )
    self.main_splitter.setHandleWidth(8)
    self.main_splitter.setChildrenCollapsible(False)

    left_panel = QtWidgets.QWidget()
    left_panel.setObjectName("surface_panel")
    left_panel.setMinimumWidth(300)
    left = QtWidgets.QVBoxLayout(left_panel)
    left.setContentsMargins(14, 12, 10, 14)
    left.setSpacing(10)

    self.playlist_tabs = QtWidgets.QTabWidget()
    self.playlist_tabs.setObjectName("playlist_tabs")

    local_page = QtWidgets.QWidget()
    local_layout = QtWidgets.QVBoxLayout(local_page)
    local_layout.setContentsMargins(10, 10, 10, 10)
    local_layout.setSpacing(9)

    playlist_header = QtWidgets.QHBoxLayout()
    playlist_header.setContentsMargins(2, 0, 2, 0)
    playlist_header.setSpacing(8)
    self.playlist_section_label = self._lbl(
        "playlist.section", playlist_header, obj_name="section_label"
    )
    self.local_playlist_count = QtWidgets.QLabel()
    self.local_playlist_count.setObjectName("status_normal")
    self.local_playlist_count.setAlignment(
        QtCore.Qt.AlignmentFlag.AlignRight
        | QtCore.Qt.AlignmentFlag.AlignVCenter
    )
    playlist_header.addWidget(self.local_playlist_count, 1)
    local_layout.addLayout(playlist_header)

    self.local_search_input = QtWidgets.QLineEdit()
    self.local_search_input.setObjectName("playlist_search")
    self.local_search_input.setPlaceholderText(
        translate("playlist.local_search_placeholder")
    )
    self.local_search_input.setClearButtonEnabled(True)
    self._i18n_widgets.setdefault(
        "playlist.local_search_placeholder", []
    ).append(("placeholder", self.local_search_input))
    self.local_search_input.textChanged.connect(
        self._queue_local_playlist_filter
    )
    local_layout.addWidget(self.local_search_input)

    self.song_list = QtWidgets.QListWidget()
    self.song_list.setObjectName("song_list")
    self.song_list.setDragDropMode(
        QtWidgets.QAbstractItemView.DragDropMode.InternalMove
    )
    self.song_list.setUniformItemSizes(True)
    self.song_list.setHorizontalScrollBarPolicy(
        QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    )
    self.song_list.model().rowsMoved.connect(self.handle_rows_moved)
    self.song_list.currentRowChanged.connect(self._on_song_selected)
    self.song_list.itemDoubleClicked.connect(
        lambda _item: self.open_song_notes_editor()
    )
    local_layout.addWidget(self.song_list, 1)

    actions = (
        ("×", "playlist.remove_tooltip", "playlist.action_remove", self.remove_song),
        ("✎", "playlist.rename_tooltip", "playlist.action_rename", self.rename_song),
        ("▣", "playlist.save_tooltip", "playlist.action_save", self.save_playlist),
        ("↥", "playlist.load_tooltip", "playlist.action_load", self.load_playlist_dialog),
        ("≡", "playlist.bulk_import_tooltip", "playlist.action_bulk", self.import_songs_bulk),
    )
    action_grid = QtWidgets.QGridLayout()
    action_grid.setContentsMargins(0, 0, 0, 0)
    action_grid.setHorizontalSpacing(4)
    action_grid.setVerticalSpacing(4)
    for index, (symbol, tip_key, label_key, callback) in enumerate(actions):
        button = self._icon_btn(symbol, tip_key, size=30)
        button.clicked.connect(callback)
        if build_flavor == "lite":
            button.setText(translate(label_key))
            button.setFixedHeight(30)
            self._i18n_widgets.setdefault(label_key, []).append(("text", button))
        action_grid.addWidget(button, index // 3, index % 3)

    self.publish_song_btn = self._icon_btn(
        "☁", "playlist.publish_tooltip", size=30
    )
    self.publish_song_btn.clicked.connect(self.publish_selected_song)
    if build_flavor != "lite":
        action_grid.addWidget(self.publish_song_btn, 2, 0, 1, 3)
    else:
        self.publish_song_btn.hide()
    local_layout.addLayout(action_grid)

    if build_flavor == "lite":
        lite_import_row = QtWidgets.QHBoxLayout()
        self.lite_vp_button = self._tr_btn(
            "playlist.open_shared", lite_import_row
        )
        self.lite_vp_button.clicked.connect(self.open_shared_catalog)
        self.lite_clipboard_button = self._tr_btn(
            "playlist.import_clipboard", lite_import_row
        )
        self.lite_clipboard_button.clicked.connect(
            self.import_shared_song_from_clipboard
        )
        local_layout.addLayout(lite_import_row)

    self.playlist_tabs.addTab(local_page, translate("playlist.local_tab"))

    shared_page = QtWidgets.QWidget()
    shared_layout = QtWidgets.QVBoxLayout(shared_page)
    shared_layout.setContentsMargins(6, 8, 6, 6)
    shared_layout.setSpacing(6)
    shared_intro = self._lbl(
        "playlist.shared_intro",
        shared_layout,
        obj_name="status_normal",
    )
    shared_intro.setWordWrap(True)

    search_row = QtWidgets.QHBoxLayout()
    self.shared_search_type = QtWidgets.QComboBox()
    self._fill_shared_search_types()
    self.shared_search_type.setMinimumWidth(112)
    search_row.addWidget(self.shared_search_type)

    self.shared_search_input = QtWidgets.QLineEdit()
    self.shared_search_input.setPlaceholderText(
        translate("playlist.shared_search_placeholder")
    )
    self._i18n_widgets.setdefault(
        "playlist.shared_search_placeholder", []
    ).append(("placeholder", self.shared_search_input))
    self.shared_search_input.textChanged.connect(self.refresh_shared_catalog)
    search_row.addWidget(self.shared_search_input, 1)
    shared_layout.addLayout(search_row)

    self.shared_catalog_info = QtWidgets.QLabel()
    self.shared_catalog_info.setObjectName("status_normal")
    shared_layout.addWidget(self.shared_catalog_info)

    self.shared_song_list = QtWidgets.QListWidget()
    self.shared_song_list.itemDoubleClicked.connect(
        lambda _item: self.add_shared_selected_to_local()
    )
    shared_layout.addWidget(self.shared_song_list, 1)

    self.shared_song_name_input = QtWidgets.QLineEdit()
    self.shared_song_name_input.setPlaceholderText(
        translate("playlist.shared_name_placeholder")
    )
    self._i18n_widgets.setdefault(
        "playlist.shared_name_placeholder", []
    ).append(("placeholder", self.shared_song_name_input))
    shared_layout.addWidget(self.shared_song_name_input)

    shared_buttons = QtWidgets.QHBoxLayout()
    shared_buttons.setSpacing(4)
    self.open_shared_btn = self._tr_btn(
        "playlist.open_shared", shared_buttons
    )
    self.open_shared_btn.clicked.connect(self.open_shared_catalog)
    self.add_shared_btn = self._tr_btn(
        "playlist.add_shared_selected", shared_buttons
    )
    self.add_shared_btn.clicked.connect(self.add_shared_selected_to_local)
    self.add_clipboard_btn = self._tr_btn(
        "playlist.import_clipboard", shared_buttons
    )
    self.add_clipboard_btn.clicked.connect(
        self.import_shared_song_from_clipboard
    )
    self.refresh_shared_btn = self._tr_btn(
        "playlist.refresh_online", shared_buttons
    )
    self.refresh_shared_btn.clicked.connect(
        self.refresh_online_shared_catalog
    )
    shared_layout.addLayout(shared_buttons)

    shared_note = self._lbl(
        "playlist.shared_api_note",
        shared_layout,
        obj_name="status_normal",
    )
    shared_note.setWordWrap(True)
    self.playlist_tabs.addTab(shared_page, translate("playlist.shared_tab"))
    self.playlist_tabs.currentChanged.connect(self._on_playlist_tab_changed)
    left.addWidget(self.playlist_tabs, 1)

    # Player controls live below the playlist in the compact vertical layout.
    right_panel = QtWidgets.QScrollArea()
    right_panel.setWidgetResizable(True)
    right_panel.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    right_panel.setObjectName("surface_panel")
    right_panel.setMinimumWidth(360)
    right_content = QtWidgets.QWidget()
    right = QtWidgets.QVBoxLayout(right_content)
    right_content.setObjectName("player_content")
    right.setContentsMargins(18, 16, 18, 18)
    right.setSpacing(12)

    player_header = QtWidgets.QHBoxLayout()
    player_header.setContentsMargins(2, 0, 2, 0)
    self.player_section_label = self._lbl(
        "player.section", player_header, obj_name="section_label"
    )
    self.current_song_label = QtWidgets.QLabel(translate("player.no_track"))
    self.current_song_label.setObjectName("current_song_title")
    self.current_song_label.setAlignment(
        QtCore.Qt.AlignmentFlag.AlignRight
        | QtCore.Qt.AlignmentFlag.AlignVCenter
    )
    self.current_song_label.setTextInteractionFlags(
        QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
    )
    self._i18n_widgets.setdefault("player.no_track", []).append(
        ("text", self.current_song_label)
    )
    player_header.addWidget(self.current_song_label, 1)
    right.addLayout(player_header)

    self.song_input = QtWidgets.QTextEdit()
    self.song_input.setPlaceholderText(translate("player.input_placeholder"))
    self.song_input.setFixedHeight(68)
    self._i18n_widgets.setdefault(
        "player.input_placeholder", []
    ).append(("placeholder", self.song_input))
    right.addWidget(self.song_input)

    self.create_song_btn = self._tr_btn("songs.add_to_playlist", right)
    self.create_song_btn.setProperty("role", "primary")
    self.create_song_btn.setFixedHeight(38)
    self.create_song_btn.setMinimumWidth(150)
    self.create_song_btn.clicked.connect(self.add_song)

    self.song_display = QtWidgets.QTextEdit()
    self.song_display.setObjectName("song_display")
    self.song_display.setReadOnly(True)
    self.song_display.setFixedHeight(88)
    right.addWidget(self.song_display)

    self.playback_progress_bar = QtWidgets.QProgressBar()
    self.playback_progress_bar.setObjectName("playback_progress")
    self.playback_progress_bar.setRange(0, 100)
    self.playback_progress_bar.setValue(0)
    self.playback_progress_bar.setTextVisible(False)
    self.playback_progress_bar.setFixedHeight(7)
    self.playback_progress_bar.setAccessibleName(
        translate("player.progress_accessible")
    )
    self._i18n_widgets.setdefault(
        "player.progress_accessible", []
    ).append(("accessible", self.playback_progress_bar))
    right.addWidget(self.playback_progress_bar)

    notes_tools = QtWidgets.QHBoxLayout()
    self.edit_notes_btn = self._tr_btn(
        "player.edit_notes", notes_tools
    )
    self.edit_notes_btn.setToolTip(translate("player.notes_click_hint"))
    self.edit_notes_btn.clicked.connect(self.open_song_notes_editor)
    notes_tools.addStretch()
    right.addLayout(notes_tools)

    transport_panel = QtWidgets.QFrame()
    transport_panel.setObjectName("transport_panel")
    transport = QtWidgets.QGridLayout(transport_panel)
    transport.setContentsMargins(9, 9, 9, 9)
    transport.setHorizontalSpacing(7)
    transport.setVerticalSpacing(7)

    self.play_btn = HoverButton("▶ " + translate("player.btn_play"))
    self.play_btn.setProperty("role", "primary")
    self.play_btn.setFixedHeight(40)
    self.play_btn.setMinimumWidth(132)
    self.play_btn.setToolTip(translate("player.start_tooltip"))
    self._i18n_widgets.setdefault(
        "player.start_tooltip", []
    ).append(("tooltip", self.play_btn))
    self.play_btn.clicked.connect(self.toggle_play)
    transport.addWidget(self.play_btn, 0, 0)

    self.freeze_btn = HoverButton("❄ " + translate("player.freeze_label"))
    self.freeze_btn.setProperty("role", "icon")
    self.freeze_btn.setFixedHeight(34)
    self.freeze_btn.setCheckable(True)
    self.freeze_btn.setToolTip(translate("player.freeze_tooltip"))
    self.freeze_btn.setStatusTip(translate("player.freeze_tooltip"))
    self.freeze_btn.setAccessibleName(translate("player.freeze_tooltip"))
    self.freeze_btn.toggled.connect(self._on_freeze_toggled)
    transport.addWidget(self.freeze_btn, 0, 1)

    self.rec_btn = QtWidgets.QPushButton(
        "● " + translate("player.btn_record")
    )
    self.rec_btn.setProperty("role", "secondary")
    self.rec_btn.setCheckable(True)
    self.rec_btn.setProperty("recording", "false")
    self.rec_btn.setFixedHeight(36)
    self.rec_btn.setMinimumWidth(112)
    self.rec_btn.setToolTip(translate("player.record_tooltip"))
    self._i18n_widgets.setdefault(
        "player.record_tooltip", []
    ).append(("tooltip", self.rec_btn))
    self.rec_btn.clicked.connect(self.toggle_recording)
    transport.addWidget(self.rec_btn, 0, 2)

    self.next_song_btn = self._icon_btn(
        "⏭", "player.next_song_tooltip", size=34
    )
    self.next_song_btn.setAccessibleName(translate("player.next_song_tooltip"))
    self.next_song_btn.setStatusTip(translate("player.next_song_tooltip"))
    self.next_song_btn.clicked.connect(
        lambda: (self.bot.next_song(), self.refresh())
    )
    transport.addWidget(self.next_song_btn, 0, 3)

    self.playback_btn = HoverButton(
        "▤ " + translate("player.btn_playback")
    )
    self.playback_btn.setProperty("role", "secondary")
    self.playback_btn.setFixedHeight(36)
    self.playback_btn.setToolTip(translate("player.playback_tooltip"))
    self.playback_btn.setStatusTip(translate("player.playback_tooltip"))
    self.playback_btn.setAccessibleName(translate("player.playback_tooltip"))
    self._i18n_widgets.setdefault(
        "player.playback_tooltip", []
    ).append(("tooltip", self.playback_btn))
    self.playback_btn.clicked.connect(self.load_and_play)
    transport.addWidget(self.playback_btn, 1, 0, 1, 2)

    self.stop_btn = HoverButton(
        "■ " + translate("player.btn_stop_playback")
    )
    self.stop_btn.setProperty("role", "secondary")
    self.stop_btn.setFixedHeight(36)
    self.stop_btn.setToolTip(translate("player.stop_playback_tooltip"))
    self.stop_btn.setStatusTip(translate("player.stop_playback_tooltip"))
    self.stop_btn.setAccessibleName(translate("player.stop_playback_tooltip"))
    self._i18n_widgets.setdefault(
        "player.stop_playback_tooltip", []
    ).append(("tooltip", self.stop_btn))
    self.stop_btn.clicked.connect(self.bot.stop_playback)
    self.stop_btn.hide()
    transport.addWidget(self.stop_btn, 1, 2)

    self.pause_btn = HoverButton("⏸")
    self.pause_btn.setProperty("role", "secondary")
    self.pause_btn.setFixedHeight(36)
    self.pause_btn.setToolTip(translate("player.pause_tooltip"))
    self.pause_btn.setStatusTip(translate("player.pause_tooltip"))
    self.pause_btn.setAccessibleName(translate("player.pause_tooltip"))
    self._i18n_widgets.setdefault(
        "player.pause_tooltip", []
    ).append(("tooltip", self.pause_btn))
    self.pause_btn.clicked.connect(self.bot.toggle_playback_pause)
    self.pause_btn.hide()
    transport.addWidget(self.pause_btn, 1, 3)

    self.next_mode_btn = self._icon_btn(
        "⇄", "player.next_mode_tooltip", size=34
    )
    self.next_mode_btn.setAccessibleName(
        translate("player.next_mode_tooltip")
    )
    self.next_mode_btn.setStatusTip(translate("player.next_mode_tooltip"))
    self.next_mode_btn.clicked.connect(self.next_mode)
    self.next_mode_btn.hide()
    transport.addWidget(self.next_mode_btn, 0, 4)
    right.addWidget(transport_panel)

    settings_toggle_row = QtWidgets.QHBoxLayout()
    self.settings_toggle_btn = self._tr_btn(
        "settings.panel_toggle", settings_toggle_row
    )
    self.settings_toggle_btn.setCheckable(True)
    self.settings_toggle_btn.setChecked(False)
    self.settings_toggle_btn.setProperty("role", "secondary")
    self.settings_toggle_btn.setMinimumHeight(36)
    right.addLayout(settings_toggle_row)

    self.tabs = QtWidgets.QTabWidget()
    self.tabs.setObjectName("player_settings_tabs")
    self.tabs.addTab(
        build_settings_tab(self, translate=translate),
        translate("settings.tab_params"),
    )
    self.tabs.addTab(
        build_midi_tab(self, translate=translate),
        translate("settings.tab_midi"),
    )
    self.tabs.setVisible(False)
    self.settings_toggle_btn.toggled.connect(self.tabs.setVisible)
    right.addWidget(self.tabs)
    right.addStretch(1)

    right_panel.setWidget(right_content)
    self.main_splitter.addWidget(left_panel)
    self.main_splitter.addWidget(right_panel)
    self.main_splitter.setStretchFactor(0, 4)
    self.main_splitter.setStretchFactor(1, 6)
    self.main_splitter.setSizes([440, 660])
    autoplay_layout.addWidget(self.main_splitter, 1)
    self.main_stack.addWidget(autoplay_page)

    # ── Trainer ─────────────────────────────────────────────────────
    trainer_page = QtWidgets.QWidget()
    trainer_layout = QtWidgets.QVBoxLayout(trainer_page)
    trainer_layout.setContentsMargins(8, 4, 8, 8)
    trainer_layout.setSpacing(6)
    self.trainer_panel = TrainerPanel(self.bot, translate=translate)
    trainer_layout.addWidget(self.trainer_panel, 1)

    trainer_tools = QtWidgets.QHBoxLayout()
    self.trainer_record_btn = self._tr_btn("trainer.record", trainer_tools)
    self.trainer_record_btn.clicked.connect(self.toggle_recording)
    self.manage_btn = self._tr_btn("playlist.manage_recordings", trainer_tools)
    self.manage_btn.clicked.connect(self.load_and_play)
    self.history_btn = self._tr_btn("playlist.history", trainer_tools)
    self.history_btn.clicked.connect(self.open_history)
    self.overlay_btn = self._tr_btn("playlist.overlay", trainer_tools)
    self.overlay_btn.clicked.connect(self.toggle_overlay)
    self.hotkeys_btn = self._tr_btn("playlist.hotkeys", trainer_tools)
    self.hotkeys_btn.clicked.connect(self.open_hotkeys)
    trainer_layout.addLayout(trainer_tools)
    self.main_stack.addWidget(trainer_page)

    # ── Editor ──────────────────────────────────────────────────────
    editor_page = QtWidgets.QWidget()
    editor_layout = QtWidgets.QVBoxLayout(editor_page)
    editor_layout.setContentsMargins(6, 2, 6, 6)
    editor_layout.setSpacing(4)
    self.composition_editor = CompositionEditorWidget(
        translate=translate,
    )
    self.composition_editor.composition_created.connect(self._add_converted_song)
    self.composition_editor.save_midi_requested.connect(
        self._export_composition_to_midi
    )
    self.main_stack.addWidget(editor_page)
    editor_layout.addWidget(self.composition_editor, 1)

    editor_actions = QtWidgets.QHBoxLayout()
    self.editor_selected_song = self._lbl(
        "navigation.editor_no_song",
        editor_actions,
        obj_name="status_normal",
    )
    self.editor_selected_song.setWordWrap(True)
    self.editor_open_btn = self._tr_btn(
        "player.edit_notes", editor_actions
    )
    self.editor_open_btn.clicked.connect(self.open_song_notes_editor)
    editor_layout.addLayout(editor_actions)

    # ── Converter ───────────────────────────────────────────────────
    converter_page = QtWidgets.QWidget()
    converter_layout = QtWidgets.QVBoxLayout(converter_page)
    converter_layout.setContentsMargins(18, 14, 18, 14)
    converter_layout.setSpacing(10)
    self._lbl(
        "navigation.converter_title",
        converter_layout,
        obj_name="section_label",
    )
    converter_hint = self._lbl(
        "navigation.converter_hint",
        converter_layout,
        obj_name="status_normal",
    )
    converter_hint.setWordWrap(True)
    self.converter_btn = self._tr_btn(
        "converter.open", converter_layout
    )
    self.converter_btn.setProperty("role", "primary")
    self.converter_btn.clicked.connect(self.open_converter)
    converter_layout.addStretch(1)
    self.main_stack.addWidget(converter_page)

    root.addWidget(self.main_stack, 1)

    # The keyboard hints remain available through the status/diagnostics
    # workflow, but are hidden from the compact player surface by default.
    self.hint = self._lbl("help.text", obj_name="status_normal")
    self.hint.setContentsMargins(8, 2, 8, 2)
    self.hint.setWordWrap(True)
    self.hint.hide()

    statusbar = QtWidgets.QFrame()
    statusbar.setObjectName("statusbar")
    statusbar.setFixedHeight(32)
    status_layout = QtWidgets.QHBoxLayout(statusbar)
    status_layout.setContentsMargins(16, 0, 16, 0)
    status_layout.setSpacing(14)
    self.status_label = QtWidgets.QLabel(translate("status.idle"))
    self.status_label.setObjectName("status_accent")
    status_layout.addWidget(self.status_label, 1)
    self.metadata_lbl = QtWidgets.QLabel("")
    self.metadata_lbl.setObjectName("status_normal")
    self.metadata_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
    status_layout.addWidget(self.metadata_lbl)
    self.pos_lbl = QtWidgets.QLabel("0/0")
    self.pos_lbl.setObjectName("status_pos")
    status_layout.addWidget(self.pos_lbl)
    root.addWidget(statusbar)

    self._configure_edition_ui()
    self.set_main_section("autoplayer")
