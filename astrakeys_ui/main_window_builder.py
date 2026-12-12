"""Build the compact, section-based AstraKeys desktop interface."""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from .composition_editor import CompositionEditorWidget
from .settings_panels import build_midi_tab, build_settings_tab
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
    titlebar.setFixedHeight(50)
    title_layout = QtWidgets.QHBoxLayout(titlebar)
    title_layout.setContentsMargins(16, 0, 14, 0)
    title_layout.setSpacing(8)

    title = QtWidgets.QLabel("AstraKeys")
    title.setObjectName("app_title")
    title_layout.addWidget(title)
    title_layout.addStretch()

    self.theme_btn = QtWidgets.QToolButton()
    self.theme_btn.setText("◐")
    self.theme_btn.setProperty("role", "icon")
    self.theme_btn.setFixedSize(36, 32)
    self.theme_btn.setToolTip(translate("titlebar.theme_tooltip"))
    self.theme_btn.setAccessibleName(translate("titlebar.theme_tooltip"))
    self._i18n_widgets.setdefault("titlebar.theme_tooltip", []).append(
        ("tooltip", self.theme_btn)
    )
    theme_menu = QtWidgets.QMenu(self.theme_btn)
    cycle_theme_action = theme_menu.addAction(translate("titlebar.theme_tooltip"))
    cycle_theme_action.triggered.connect(
        lambda _checked=False: self._cycle_theme()
    )
    custom_theme_action = theme_menu.addAction(translate("titlebar.custom_theme"))
    custom_theme_action.triggered.connect(
        lambda _checked=False: self._open_custom_theme()
    )
    self._i18n_widgets.setdefault("titlebar.theme_tooltip", []).append(
        ("text", cycle_theme_action)
    )
    self._i18n_widgets.setdefault("titlebar.custom_theme", []).append(
        ("text", custom_theme_action)
    )
    self.theme_menu_actions = {
        "cycle": cycle_theme_action,
        "custom": custom_theme_action,
    }
    self.theme_btn.setMenu(theme_menu)
    self.theme_btn.setPopupMode(
        QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
    )
    title_layout.addWidget(self.theme_btn)

    self.lang_combo = QtWidgets.QComboBox()
    for code in supported_langs:
        self.lang_combo.addItem(lang_labels[code], code)
    self.lang_combo.setCurrentIndex(supported_langs.index(translator.lang))
    self.lang_combo.setFixedWidth(96)
    self.lang_combo.setToolTip(translate("titlebar.lang_tooltip"))
    self.lang_combo.currentIndexChanged.connect(self._change_lang)
    title_layout.addWidget(self.lang_combo)

    self.more_btn = self._icon_btn("⋯", "titlebar.more_tooltip", size=32)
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

    self.root_view_stack = QtWidgets.QStackedWidget(self)
    self.root_view_stack.setObjectName("root_view_stack")
    root.addWidget(self.root_view_stack, 1)

    self.home_page = QtWidgets.QWidget()
    self.home_page.setObjectName("home_page")
    home_layout = QtWidgets.QVBoxLayout(self.home_page)
    home_layout.setContentsMargins(28, 24, 28, 28)
    home_layout.setSpacing(0)
    home_layout.addStretch(1)

    self.home_title_label = QtWidgets.QLabel("AstraKeys")
    self.home_title_label.setObjectName("home_title")
    self.home_title_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    home_layout.addWidget(self.home_title_label)

    home_subtitle = QtWidgets.QLabel(translate("home.subtitle"))
    home_subtitle.setObjectName("home_subtitle")
    home_subtitle.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    home_subtitle.setWordWrap(True)
    home_layout.addWidget(home_subtitle)
    self._i18n_widgets.setdefault("home.subtitle", []).append(
        ("text", home_subtitle)
    )
    home_layout.addSpacing(30)

    cards_host = QtWidgets.QWidget()
    cards_host.setObjectName("home_cards_host")
    cards_host.setMaximumWidth(760)
    cards_grid = QtWidgets.QGridLayout(cards_host)
    cards_grid.setContentsMargins(0, 0, 0, 0)
    cards_grid.setHorizontalSpacing(14)
    cards_grid.setVerticalSpacing(14)

    self.home_cards = {}
    home_card_specs = (
        ("autoplayer", "navigation.autoplayer", "home.autoplayer_description", "▶"),
        ("trainer", "navigation.trainer", "home.trainer_description", "♫"),
        ("editor", "navigation.editor", "home.editor_description", "✎"),
        ("converter", "navigation.converter", "home.converter_description", "⇄"),
    )

    def open_workspace_section(section: str):
        self.set_main_section(section)
        self.root_view_stack.setCurrentWidget(self.workspace_page)
        title.setVisible(True)

    for index, (section, title_key, description_key, symbol) in enumerate(
        home_card_specs
    ):
        card = QtWidgets.QPushButton()
        card.setObjectName(f"home_{section}_card")
        card.setProperty("role", "home_card")
        card.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        card.setMinimumSize(270, 126)
        card.setAccessibleName(translate(title_key))
        card.setAccessibleDescription(translate(description_key))
        card_layout = QtWidgets.QVBoxLayout(card)
        card_layout.setContentsMargins(18, 15, 18, 15)
        card_layout.setSpacing(8)

        card_heading = QtWidgets.QHBoxLayout()
        card_icon = QtWidgets.QLabel(symbol)
        card_icon.setObjectName("home_card_icon")
        card_icon.setAttribute(
            QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        card_name = QtWidgets.QLabel(translate(title_key))
        card_name.setObjectName("home_card_title")
        card_name.setAttribute(
            QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        card_heading.addWidget(card_icon)
        card_heading.addWidget(card_name)
        card_heading.addStretch(1)
        card_arrow = QtWidgets.QLabel("›")
        card_arrow.setObjectName("home_card_arrow")
        card_arrow.setAttribute(
            QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        card_heading.addWidget(card_arrow)
        card_layout.addLayout(card_heading)

        card_description = QtWidgets.QLabel(translate(description_key))
        card_description.setObjectName("home_card_description")
        card_description.setWordWrap(True)
        card_description.setAttribute(
            QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        card_layout.addWidget(card_description)
        card_layout.addStretch(1)

        self._i18n_widgets.setdefault(title_key, []).append(
            ("text", card_name)
        )
        self._i18n_widgets.setdefault(description_key, []).append(
            ("text", card_description)
        )
        card.clicked.connect(
            lambda _checked=False, target=section: open_workspace_section(target)
        )
        self.home_cards[section] = card
        cards_grid.addWidget(card, index // 2, index % 2)

    home_layout.addWidget(
        cards_host, 0, QtCore.Qt.AlignmentFlag.AlignHCenter
    )
    home_layout.addStretch(1)
    self.root_view_stack.addWidget(self.home_page)

    self.workspace_page = QtWidgets.QWidget()
    self.workspace_page.setObjectName("workspace_page")
    workspace_layout = QtWidgets.QVBoxLayout(self.workspace_page)
    workspace_layout.setContentsMargins(0, 0, 0, 0)
    workspace_layout.setSpacing(0)

    workspace_toolbar = QtWidgets.QFrame()
    workspace_toolbar.setObjectName("workspace_toolbar")
    workspace_toolbar_layout = QtWidgets.QHBoxLayout(workspace_toolbar)
    workspace_toolbar_layout.setContentsMargins(14, 7, 14, 7)
    workspace_toolbar_layout.setSpacing(12)

    self.back_to_menu_btn = self._tr_btn(
        "navigation.back_to_menu", workspace_toolbar_layout
    )
    self.back_to_menu_btn.setObjectName("back_to_menu_btn")
    self.back_to_menu_btn.setProperty("role", "back")
    self.back_to_menu_btn.setFixedHeight(32)
    self.back_to_menu_btn.setCursor(
        QtCore.Qt.CursorShape.PointingHandCursor
    )

    self.workspace_section_label = QtWidgets.QLabel(
        translate("navigation.autoplayer")
    )
    self.workspace_section_label.setObjectName("workspace_section_title")
    workspace_toolbar_layout.addWidget(self.workspace_section_label, 1)

    def show_home_menu():
        if (
            getattr(self, "current_main_section", None) == "trainer"
            and hasattr(self, "trainer_panel")
        ):
            self.trainer_panel.deactivate()
        self.root_view_stack.setCurrentWidget(self.home_page)
        title.setVisible(False)

    self.back_to_menu_btn.clicked.connect(
        lambda _checked=False: show_home_menu()
    )
    workspace_layout.addWidget(workspace_toolbar)
    self.root_view_stack.addWidget(self.workspace_page)
    self._i18n_widgets.setdefault("navigation.back_to_menu", []).append(
        ("text", self.back_to_menu_btn)
    )
    title.setVisible(False)

    navigation = QtWidgets.QFrame()
    navigation.setObjectName("main_navigation")
    navigation_layout = QtWidgets.QHBoxLayout(navigation)
    navigation_layout.setContentsMargins(10, 7, 10, 7)
    navigation_layout.setSpacing(7)

    self.main_stack = QtWidgets.QStackedWidget()
    self.navigation_buttons = {}

    def add_navigation_button(section: str, key: str):
        button = self._tr_btn(key)
        button.setCheckable(True)
        button.setProperty("role", "nav")
        button.setMinimumHeight(36)
        button.setMaximumHeight(40)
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
    workspace_layout.addWidget(navigation)

    # ── Autoplayer ──────────────────────────────────────────────────
    autoplay_page = QtWidgets.QWidget()
    autoplay_layout = QtWidgets.QVBoxLayout(autoplay_page)
    autoplay_layout.setContentsMargins(12, 10, 12, 12)
    autoplay_layout.setSpacing(8)

    self.main_splitter = QtWidgets.QSplitter(
        QtCore.Qt.Orientation.Horizontal, autoplay_page
    )
    self.main_splitter.setHandleWidth(8)
    self.main_splitter.setChildrenCollapsible(False)

    left_panel = QtWidgets.QWidget()
    left_panel.setObjectName("playlist_panel")
    left_panel.setMinimumWidth(300)
    left = QtWidgets.QVBoxLayout(left_panel)
    left.setContentsMargins(0, 0, 0, 0)
    left.setSpacing(4)

    self.playlist_tabs = QtWidgets.QTabWidget()

    local_page = QtWidgets.QWidget()
    local_layout = QtWidgets.QVBoxLayout(local_page)
    local_layout.setContentsMargins(10, 10, 10, 10)
    local_layout.setSpacing(7)

    self.playlist_section_label = self._lbl(
        "playlist.section", local_layout, obj_name="section_label"
    )
    self.local_search_input = QtWidgets.QLineEdit()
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

    self.local_playlist_count = QtWidgets.QLabel()
    self.local_playlist_count.setObjectName("status_normal")
    local_layout.addWidget(self.local_playlist_count)

    self.song_list = QtWidgets.QListWidget()
    self.song_list.setDragDropMode(
        QtWidgets.QAbstractItemView.DragDropMode.InternalMove
    )
    self.song_list.model().rowsMoved.connect(self.handle_rows_moved)
    self.song_list.currentRowChanged.connect(self._on_song_selected)
    self.song_list.itemDoubleClicked.connect(
        lambda _item: self.open_song_notes_editor()
    )
    local_layout.addWidget(self.song_list, 1)

    actions = (
        ("🗑", "playlist.remove_tooltip", "playlist.action_remove", self.remove_song),
        ("✏", "playlist.rename_tooltip", "playlist.action_rename", self.rename_song),
        ("💾", "playlist.save_tooltip", "playlist.action_save", self.save_playlist),
        ("📂", "playlist.load_tooltip", "playlist.action_load", self.load_playlist_dialog),
        ("📚", "playlist.bulk_import_tooltip", "playlist.action_bulk", self.import_songs_bulk),
    )
    action_grid = QtWidgets.QGridLayout()
    action_grid.setContentsMargins(0, 0, 0, 0)
    action_grid.setHorizontalSpacing(4)
    action_grid.setVerticalSpacing(4)
    for index, (symbol, tip_key, label_key, callback) in enumerate(actions):
        button = self._icon_btn(symbol, tip_key, size=34)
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
    shared_layout.setContentsMargins(6, 6, 6, 6)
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

    # Player controls sit beside the playlist in the main workspace.
    right_panel = QtWidgets.QScrollArea()
    right_panel.setObjectName("player_scroll_area")
    right_panel.setWidgetResizable(True)
    right_panel.setMinimumWidth(340)
    right_panel.setHorizontalScrollBarPolicy(
        QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    )
    right_panel.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    right_content = QtWidgets.QWidget()
    right_content.setObjectName("player_panel")
    right = QtWidgets.QVBoxLayout(right_content)
    right.setContentsMargins(14, 14, 14, 14)
    right.setSpacing(8)
    self._lbl("player.section", right, obj_name="section_label")

    self.song_input = QtWidgets.QTextEdit()
    self.song_input.setPlaceholderText(translate("player.input_placeholder"))
    self.song_input.setFixedHeight(64)
    self._i18n_widgets.setdefault(
        "player.input_placeholder", []
    ).append(("placeholder", self.song_input))
    right.addWidget(self.song_input)

    self.create_song_btn = self._tr_btn("songs.add_to_playlist", right)
    self.create_song_btn.setProperty("role", "primary")
    self.create_song_btn.setFixedHeight(32)
    self.create_song_btn.clicked.connect(self.add_song)

    self.song_display = QtWidgets.QTextEdit()
    self.song_display.setObjectName("song_display")
    self.song_display.setReadOnly(True)
    self.song_display.setFixedHeight(76)
    right.addWidget(self.song_display)

    notes_tools = QtWidgets.QHBoxLayout()
    self.edit_notes_btn = self._tr_btn(
        "player.edit_notes", notes_tools
    )
    self.edit_notes_btn.setToolTip(translate("player.notes_click_hint"))
    self.edit_notes_btn.clicked.connect(self.open_song_notes_editor)
    notes_tools.addStretch()
    right.addLayout(notes_tools)

    transport = QtWidgets.QGridLayout()
    transport.setHorizontalSpacing(7)
    transport.setVerticalSpacing(6)

    self.play_btn = HoverButton("▶")
    self.play_btn.setProperty("role", "primary")
    self.play_btn.setFixedHeight(38)
    self.play_btn.setToolTip(translate("player.start_tooltip"))
    self._i18n_widgets.setdefault(
        "player.start_tooltip", []
    ).append(("tooltip", self.play_btn))
    self.play_btn.clicked.connect(self.toggle_play)
    transport.addWidget(self.play_btn, 0, 0)

    self.freeze_btn = HoverButton("❄ " + translate("player.freeze_label"))
    self.freeze_btn.setProperty("role", "icon")
    self.freeze_btn.setFixedHeight(36)
    self.freeze_btn.setCheckable(True)
    self.freeze_btn.setToolTip(translate("player.freeze_tooltip"))
    self.freeze_btn.setStatusTip(translate("player.freeze_tooltip"))
    self.freeze_btn.setAccessibleName(translate("player.freeze_tooltip"))
    self.freeze_btn.toggled.connect(self._on_freeze_toggled)
    transport.addWidget(self.freeze_btn, 0, 1)

    self.rec_btn = QtWidgets.QPushButton("●")
    self.rec_btn.setProperty("role", "icon")
    self.rec_btn.setCheckable(True)
    self.rec_btn.setProperty("recording", "false")
    self.rec_btn.setFixedHeight(36)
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
        "🎵 " + translate("player.btn_playback")
    )
    self.playback_btn.setProperty("role", "icon")
    self.playback_btn.setFixedHeight(32)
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
    self.stop_btn.setProperty("role", "icon")
    self.stop_btn.setFixedHeight(32)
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
    self.pause_btn.setProperty("role", "icon")
    self.pause_btn.setFixedHeight(32)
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
        "🔀", "player.next_mode_tooltip", size=32
    )
    self.next_mode_btn.setAccessibleName(
        translate("player.next_mode_tooltip")
    )
    self.next_mode_btn.setStatusTip(translate("player.next_mode_tooltip"))
    self.next_mode_btn.clicked.connect(self.next_mode)
    self.next_mode_btn.hide()
    transport.addWidget(self.next_mode_btn, 0, 4)
    right.addLayout(transport)

    settings_toggle_row = QtWidgets.QHBoxLayout()
    self.settings_toggle_btn = self._tr_btn(
        "settings.panel_toggle", settings_toggle_row
    )
    self.settings_toggle_btn.setCheckable(True)
    self.settings_toggle_btn.setChecked(False)
    right.addLayout(settings_toggle_row)

    self.tabs = QtWidgets.QTabWidget()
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
    self.main_splitter.setStretchFactor(1, 5)
    self.main_splitter.setSizes([420, 560])
    autoplay_layout.addWidget(self.main_splitter, 1)
    self.main_stack.addWidget(autoplay_page)

    # ── Trainer ─────────────────────────────────────────────────────
    trainer_page = QtWidgets.QWidget()
    trainer_layout = QtWidgets.QVBoxLayout(trainer_page)
    trainer_layout.setContentsMargins(12, 10, 12, 12)
    trainer_layout.setSpacing(8)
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
    editor_layout.setContentsMargins(12, 10, 12, 12)
    editor_layout.setSpacing(8)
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

    workspace_layout.addWidget(self.main_stack, 1)

    # The keyboard hints remain available through the status/diagnostics
    # workflow, but are hidden from the compact player surface by default.
    self.hint = self._lbl("help.text", obj_name="status_normal")
    self.hint.setContentsMargins(8, 2, 8, 2)
    self.hint.setWordWrap(True)
    self.hint.hide()

    statusbar = QtWidgets.QFrame()
    statusbar.setObjectName("statusbar")
    statusbar.setFixedHeight(30)
    status_layout = QtWidgets.QHBoxLayout(statusbar)
    status_layout.setContentsMargins(14, 0, 14, 0)
    status_layout.setSpacing(12)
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
    workspace_layout.addWidget(statusbar)

    self._configure_edition_ui()
    self.set_main_section("autoplayer")
    self.root_view_stack.setCurrentWidget(self.home_page)
