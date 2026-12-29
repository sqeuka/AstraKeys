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

    self.back_to_menu_btn = self._icon_btn(
        "←", "navigation.back_to_menu", size=32
    )
    self.back_to_menu_btn.setObjectName("back_to_menu_btn")
    self.back_to_menu_btn.setProperty("role", "back")
    self.back_to_menu_btn.setCursor(
        QtCore.Qt.CursorShape.PointingHandCursor
    )
    self.back_to_menu_btn.hide()
    title_layout.addWidget(self.back_to_menu_btn)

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
    self.theme_menu_actions = {}
    for theme_key in ("gold", "graphite", "light"):
        theme_action = theme_menu.addAction(translate(f"theme.{theme_key}"))
        theme_action.triggered.connect(
            lambda _checked=False, target=theme_key: self._apply_theme(target)
        )
        self._i18n_widgets.setdefault(f"theme.{theme_key}", []).append(
            ("text", theme_action)
        )
        self.theme_menu_actions[theme_key] = theme_action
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
        self.back_to_menu_btn.setVisible(True)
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

    def show_home_menu():
        if (
            getattr(self, "current_main_section", None) == "trainer"
            and hasattr(self, "trainer_panel")
        ):
            self.trainer_panel.deactivate()
        self.root_view_stack.setCurrentWidget(self.home_page)
        self.back_to_menu_btn.hide()
        title.setVisible(False)

    self.back_to_menu_btn.clicked.connect(
        lambda _checked=False: show_home_menu()
    )
    self.root_view_stack.addWidget(self.workspace_page)
    title.setVisible(False)

    # Home cards are the only module selector. Keep this stack alive so
    # switching workspaces never recreates module state.
    self.main_stack = QtWidgets.QStackedWidget()
    self.navigation_buttons = {}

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
        ("playlist.action_remove", self.remove_song),
        ("playlist.action_rename", self.rename_song),
        ("playlist.action_save", self.save_playlist),
        ("playlist.action_load", self.load_playlist_dialog),
        ("playlist.action_bulk", self.import_songs_bulk),
    )
    self.playlist_actions_menu = QtWidgets.QMenu(local_page)
    for label_key, callback in actions:
        action = self.playlist_actions_menu.addAction(translate(label_key))
        action.triggered.connect(
            lambda _checked=False, handler=callback: handler()
        )
        self._i18n_widgets.setdefault(label_key, []).append(("text", action))

    self.publish_song_btn = self._icon_btn(
        "☁", "playlist.publish_tooltip", size=30
    )
    self.publish_song_btn.setParent(local_page)
    self.publish_song_btn.clicked.connect(self.publish_selected_song)
    self.publish_song_btn.hide()
    if build_flavor != "lite":
        self.playlist_actions_menu.addSeparator()
        publish_action = self.playlist_actions_menu.addAction(
            translate("playlist.publish_tooltip")
        )
        publish_action.triggered.connect(self.publish_selected_song)
        self._i18n_widgets.setdefault("playlist.publish_tooltip", []).append(
            ("text", publish_action)
        )

    self.playlist_manage_btn = QtWidgets.QToolButton()
    self.playlist_manage_btn.setText(translate("playlist.manage"))
    self.playlist_manage_btn.setToolButtonStyle(
        QtCore.Qt.ToolButtonStyle.ToolButtonTextOnly
    )
    self.playlist_manage_btn.setPopupMode(
        QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
    )
    self.playlist_manage_btn.setMenu(self.playlist_actions_menu)
    self.playlist_manage_btn.setFixedHeight(32)
    self._i18n_widgets.setdefault("playlist.manage", []).append(
        ("text", self.playlist_manage_btn)
    )
    local_layout.addWidget(self.playlist_manage_btn)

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

    self.roblox_only_checkbox = self._tr_chk(
        "player.roblox_only_mode", right
    )
    self.roblox_only_checkbox.setToolTip(
        translate("player.roblox_only_tooltip")
    )
    self.roblox_only_checkbox.setChecked(
        bool(getattr(self.bot, "roblox_only_output", False))
    )
    self._i18n_widgets.setdefault(
        "player.roblox_only_tooltip", []
    ).append(("tooltip", self.roblox_only_checkbox))
    set_output_mode = getattr(self.bot, "set_roblox_only_output", None)
    if callable(set_output_mode):
        self.roblox_only_checkbox.toggled.connect(set_output_mode)
    else:
        self.roblox_only_checkbox.setEnabled(False)
    self.roblox_only_checkbox.setVisible(
        getattr(self.bot, "roblox_keyboard", None) is not None
    )

    self.target_status_label = QtWidgets.QLabel(
        translate("player.target_checking")
    )
    self.target_status_label.setObjectName("target_status")
    self.target_status_label.setWordWrap(True)
    self.target_status_label.setToolTip(translate("player.target_tooltip"))
    self.target_status_label.setMinimumHeight(30)
    self._i18n_widgets.setdefault("player.target_checking", []).append(
        ("text", self.target_status_label)
    )
    self._i18n_widgets.setdefault("player.target_tooltip", []).append(
        ("tooltip", self.target_status_label)
    )
    right.addWidget(self.target_status_label)

    self.note_input_toggle_btn = QtWidgets.QToolButton()
    self.note_input_toggle_btn.setText(translate("player.add_notes_toggle"))
    self.note_input_toggle_btn.setCheckable(True)
    self.note_input_toggle_btn.setToolButtonStyle(
        QtCore.Qt.ToolButtonStyle.ToolButtonTextOnly
    )
    self._i18n_widgets.setdefault("player.add_notes_toggle", []).append(
        ("text", self.note_input_toggle_btn)
    )
    self.note_input_panel = QtWidgets.QWidget()
    note_input_layout = QtWidgets.QVBoxLayout(self.note_input_panel)
    note_input_layout.setContentsMargins(0, 0, 0, 0)
    note_input_layout.setSpacing(6)
    self.song_input = QtWidgets.QTextEdit()
    self.song_input.setPlaceholderText(translate("player.input_placeholder"))
    self.song_input.setFixedHeight(64)
    self._i18n_widgets.setdefault(
        "player.input_placeholder", []
    ).append(("placeholder", self.song_input))
    note_input_layout.addWidget(self.song_input)

    self.create_song_btn = self._tr_btn(
        "songs.add_to_playlist", note_input_layout
    )
    self.create_song_btn.setProperty("role", "primary")
    self.create_song_btn.setFixedHeight(32)
    self.create_song_btn.clicked.connect(self.add_song)
    self.note_input_panel.hide()
    self.note_input_toggle_btn.toggled.connect(
        self.note_input_panel.setVisible
    )
    right.addWidget(self.note_input_toggle_btn)
    right.addWidget(self.note_input_panel)

    self.song_display = QtWidgets.QTextEdit()
    self.song_display.setObjectName("song_display")
    self.song_display.setReadOnly(True)
    self.song_display.setFixedHeight(62)
    right.addWidget(self.song_display)

    notes_tools = QtWidgets.QHBoxLayout()
    self.edit_notes_btn = self._tr_btn(
        "player.edit_notes", notes_tools
    )
    self.edit_notes_btn.setToolTip(translate("player.notes_click_hint"))
    self.edit_notes_btn.clicked.connect(self.open_song_notes_editor)
    notes_tools.addStretch()
    right.addLayout(notes_tools)

    transport = QtWidgets.QHBoxLayout()
    transport.setSpacing(8)

    self.play_btn = HoverButton("▶ " + translate("player.btn_play"))
    self.play_btn.setProperty("role", "primary")
    self.play_btn.setFixedHeight(46)
    self.play_btn.setMinimumWidth(180)
    self.play_btn.setToolTip(translate("player.start_tooltip"))
    self.play_btn.setAccessibleName(translate("player.btn_play"))
    self._i18n_widgets.setdefault(
        "player.start_tooltip", []
    ).append(("tooltip", self.play_btn))
    self.play_btn.clicked.connect(self.toggle_play)
    transport.addWidget(self.play_btn, 1)

    self.pause_btn = HoverButton("⏸ " + translate("player.btn_pause_playback"))
    self.pause_btn.setProperty("role", "icon")
    self.pause_btn.setFixedHeight(40)
    self.pause_btn.setToolTip(translate("player.pause_tooltip"))
    self.pause_btn.setStatusTip(translate("player.pause_tooltip"))
    self.pause_btn.setAccessibleName(translate("player.pause_tooltip"))
    self._i18n_widgets.setdefault(
        "player.pause_tooltip", []
    ).append(("tooltip", self.pause_btn))
    self.pause_btn.clicked.connect(self.bot.toggle_playback_pause)
    self.pause_btn.hide()
    transport.addWidget(self.pause_btn)

    self.stop_btn = HoverButton("■ " + translate("player.btn_stop_playback"))
    self.stop_btn.setProperty("role", "danger")
    self.stop_btn.setFixedHeight(40)
    self.stop_btn.setToolTip(translate("player.stop_playback_tooltip"))
    self.stop_btn.setStatusTip(translate("player.stop_playback_tooltip"))
    self.stop_btn.setAccessibleName(translate("player.stop_playback_tooltip"))
    self._i18n_widgets.setdefault(
        "player.stop_playback_tooltip", []
    ).append(("tooltip", self.stop_btn))
    self.stop_btn.clicked.connect(self.bot.stop_transport)
    self.stop_btn.hide()
    transport.addWidget(self.stop_btn)

    # Less-used controls remain available, but no longer compete with Play.
    self.freeze_btn = HoverButton("❄ " + translate("player.freeze_label"))
    self.freeze_btn.setProperty("role", "icon")
    self.freeze_btn.setCheckable(True)
    self.freeze_btn.setToolTip(translate("player.freeze_tooltip"))
    self.freeze_btn.setStatusTip(translate("player.freeze_tooltip"))
    self.freeze_btn.setAccessibleName(translate("player.freeze_tooltip"))
    self.freeze_btn.toggled.connect(self._on_freeze_toggled)
    self.freeze_btn.hide()

    self.rec_btn = QtWidgets.QPushButton("●")
    self.rec_btn.setCheckable(True)
    self.rec_btn.setProperty("recording", "false")
    self.rec_btn.setToolTip(translate("player.record_tooltip"))
    self._i18n_widgets.setdefault(
        "player.record_tooltip", []
    ).append(("tooltip", self.rec_btn))
    self.rec_btn.clicked.connect(self.toggle_recording)
    self.rec_btn.hide()

    self.next_song_btn = self._icon_btn(
        "⏭", "player.next_song_tooltip", size=34
    )
    self.next_song_btn.clicked.connect(
        lambda: (self.bot.next_song(), self.refresh())
    )
    self.next_song_btn.hide()

    self.playback_btn = HoverButton("🎵 " + translate("player.btn_playback"))
    self.playback_btn.setToolTip(translate("player.playback_tooltip"))
    self._i18n_widgets.setdefault(
        "player.playback_tooltip", []
    ).append(("tooltip", self.playback_btn))
    self.playback_btn.clicked.connect(self.load_and_play)
    self.playback_btn.hide()

    self.next_mode_btn = self._icon_btn(
        "🔀", "player.next_mode_tooltip", size=32
    )
    self.next_mode_btn.clicked.connect(self.next_mode)
    self.next_mode_btn.hide()

    self.more_controls_menu = QtWidgets.QMenu(right_content)
    self.freeze_action = self.more_controls_menu.addAction(
        translate("player.freeze_label")
    )
    self.freeze_action.setCheckable(True)
    self.freeze_action.triggered.connect(
        lambda _checked=False: self.freeze_btn.click()
    )
    self._i18n_widgets.setdefault("player.freeze_label", []).append(
        ("text", self.freeze_action)
    )
    self.more_controls_menu.addAction(
        translate("player.next_song_tooltip")
    ).triggered.connect(lambda _checked=False: self.next_song_btn.click())
    self._i18n_widgets.setdefault("player.next_song_tooltip", []).append(
        ("text", self.more_controls_menu.actions()[-1])
    )
    self.more_controls_menu.addAction(
        translate("player.next_mode_tooltip")
    ).triggered.connect(lambda _checked=False: self.next_mode_btn.click())
    self._i18n_widgets.setdefault("player.next_mode_tooltip", []).append(
        ("text", self.more_controls_menu.actions()[-1])
    )
    if build_flavor != "lite":
        self.record_action = self.more_controls_menu.addAction(
            translate("player.record_tooltip")
        )
        self.record_action.setCheckable(True)
        self.record_action.triggered.connect(
            lambda _checked=False: self.rec_btn.click()
        )
        self._i18n_widgets.setdefault("player.record_tooltip", []).append(
            ("text", self.record_action)
        )
        self.more_controls_menu.addAction(
            translate("player.playback_tooltip")
        ).triggered.connect(lambda _checked=False: self.playback_btn.click())
        self._i18n_widgets.setdefault("player.playback_tooltip", []).append(
            ("text", self.more_controls_menu.actions()[-1])
        )
    self.more_controls_btn = QtWidgets.QToolButton()
    self.more_controls_btn.setText("⋯ " + translate("player.more_controls"))
    self.more_controls_btn.setPopupMode(
        QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
    )
    self.more_controls_btn.setMenu(self.more_controls_menu)
    self._i18n_widgets.setdefault("player.more_controls", []).append(
        ("text", self.more_controls_btn)
    )
    transport.addWidget(self.more_controls_btn)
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
    self.trainer_record_btn.setProperty("role", "primary")
    self.trainer_record_btn.setMinimumWidth(180)
    self.trainer_record_btn.setMinimumHeight(42)
    self.trainer_record_btn.clicked.connect(self.toggle_recording)

    self.manage_btn = self._tr_btn("playlist.manage_recordings")
    self.manage_btn.setParent(trainer_page)
    self.manage_btn.clicked.connect(self.load_and_play)
    self.history_btn = self._tr_btn("playlist.history")
    self.history_btn.setParent(trainer_page)
    self.history_btn.clicked.connect(self.open_history)
    self.overlay_btn = self._tr_btn("playlist.overlay")
    self.overlay_btn.setParent(trainer_page)
    self.overlay_btn.clicked.connect(self.toggle_overlay)
    self.hotkeys_btn = self._tr_btn("playlist.hotkeys")
    self.hotkeys_btn.setParent(trainer_page)
    self.hotkeys_btn.clicked.connect(self.open_hotkeys)
    for secondary_button in (
        self.manage_btn, self.history_btn, self.overlay_btn, self.hotkeys_btn
    ):
        secondary_button.hide()

    self.trainer_more_menu = QtWidgets.QMenu(trainer_page)
    for label_key, target_button in (
        ("playlist.manage_recordings", self.manage_btn),
        ("playlist.history", self.history_btn),
        ("playlist.overlay", self.overlay_btn),
        ("playlist.hotkeys", self.hotkeys_btn),
    ):
        action = self.trainer_more_menu.addAction(translate(label_key))
        action.triggered.connect(
            lambda _checked=False, button=target_button: button.click()
        )
        self._i18n_widgets.setdefault(label_key, []).append(("text", action))

    self.trainer_more_btn = QtWidgets.QToolButton()
    self.trainer_more_btn.setText("⋯ " + translate("trainer.more_tools"))
    self.trainer_more_btn.setPopupMode(
        QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup
    )
    self.trainer_more_btn.setMenu(self.trainer_more_menu)
    self._i18n_widgets.setdefault("trainer.more_tools", []).append(
        ("text", self.trainer_more_btn)
    )
    trainer_tools.addWidget(self.trainer_more_btn)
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
