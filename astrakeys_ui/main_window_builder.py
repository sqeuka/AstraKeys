"""Build the main AstraKeys desktop window from an injected UI host.

The builder owns widget construction only. Application state, callbacks,
translation resources and dialog implementations are provided by the host.
This keeps the UI tree out of the application composition module without
changing the existing BotGUI behaviour.
"""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets

from .settings_panels import build_midi_tab, build_settings_tab
from .widgets import HoverButton
from .settings_panels import build_midi_tab, build_settings_tab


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
    """Construct the main window widget tree on ``self``."""
    root = QtWidgets.QVBoxLayout(self)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(0)

    tb = QtWidgets.QFrame()
    tb.setObjectName("titlebar"); tb.setFixedHeight(46)
    tbl = QtWidgets.QHBoxLayout(tb)
    tbl.setContentsMargins(18, 0, 14, 0); tbl.setSpacing(8)
    title = QtWidgets.QLabel("AstraKeys"); title.setObjectName("app_title")
    tbl.addWidget(title); tbl.addStretch()

    self.theme_btn = self._icon_btn("🎨", 'titlebar.theme_tooltip')
    self.theme_btn.clicked.connect(self._cycle_theme); tbl.addWidget(self.theme_btn)
    self.custom_theme_btn = self._icon_btn("🖌", 'titlebar.custom_theme')
    self.custom_theme_btn.clicked.connect(self._open_custom_theme); tbl.addWidget(self.custom_theme_btn)
    self.lang_combo = QtWidgets.QComboBox()
    for code in supported_langs:
        self.lang_combo.addItem(lang_labels[code], code)
    self.lang_combo.setCurrentIndex(supported_langs.index(translator.lang))
    self.lang_combo.setFixedWidth(120)
    self.lang_combo.currentIndexChanged.connect(self._change_lang)
    tbl.addWidget(self.lang_combo)
    self.bug_report_btn = self._tr_btn("bug.report")
    self.bug_report_btn.setMinimumWidth(132)
    self.bug_report_btn.setToolTip("Ctrl+Shift+B")
    self.bug_report_btn.clicked.connect(
        lambda: bug_report_dialog(self, keyboard_backend=self.bot.keyboard_backend).exec()
    )
    tbl.addWidget(self.bug_report_btn)
    self.log_btn = self._icon_btn("📋", 'titlebar.log_tooltip')
    self.log_btn.clicked.connect(lambda: log_viewer_dialog(self).exec())
    tbl.addWidget(self.log_btn)
    self.about_btn = self._icon_btn("ⓘ", 'titlebar.about_tooltip')
    self.about_btn.clicked.connect(self.show_about)
    tbl.addWidget(self.about_btn)
    root.addWidget(tb)

    accent = QtWidgets.QFrame(); accent.setObjectName("accent_line"); accent.setFixedHeight(1)
    root.addWidget(accent)

    body = QtWidgets.QWidget()
    bl = QtWidgets.QHBoxLayout(body)
    bl.setContentsMargins(16, 14, 16, 14); bl.setSpacing(16)

    left_panel = QtWidgets.QWidget(body)
    left_panel.setMinimumWidth(280)
    left = QtWidgets.QVBoxLayout(left_panel)
    left.setContentsMargins(0, 0, 0, 0)
    left.setSpacing(8)

    self.playlist_tabs = QtWidgets.QTabWidget()

    local_page = QtWidgets.QWidget()
    local_layout = QtWidgets.QVBoxLayout(local_page)
    local_layout.setContentsMargins(8, 8, 8, 8)
    local_layout.setSpacing(8)
    self.playlist_section_label = self._lbl('playlist.section', local_layout, obj_name='section_label')
    self.local_search_input = QtWidgets.QLineEdit()
    self.local_search_input.setPlaceholderText(
        translate('playlist.local_search_placeholder')
    )
    self.local_search_input.setClearButtonEnabled(True)
    self._i18n_widgets.setdefault(
        'playlist.local_search_placeholder', []
    ).append(('placeholder', self.local_search_input))
    self.local_search_input.textChanged.connect(
        self._queue_local_playlist_filter
    )
    local_layout.addWidget(self.local_search_input)

    self.local_playlist_count = QtWidgets.QLabel()
    self.local_playlist_count.setObjectName("status_normal")
    local_layout.addWidget(self.local_playlist_count)

    self.song_list = QtWidgets.QListWidget()
    self.song_list.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
    self.song_list.model().rowsMoved.connect(self.handle_rows_moved)
    self.song_list.currentRowChanged.connect(self._on_song_selected)
    local_layout.addWidget(self.song_list, 1)

    pl_btns = (
        QtWidgets.QVBoxLayout()
        if build_flavor == "lite"
        else QtWidgets.QHBoxLayout()
    )
    pl_btns.setSpacing(4)
    playlist_actions = [
        ("＋", 'playlist.add_tooltip', 'playlist.action_add', self.add_song),
        ("🗑", 'playlist.remove_tooltip', 'playlist.action_remove', self.remove_song),
        ("✏", 'playlist.rename_tooltip', 'playlist.action_rename', self.rename_song),
        ("💾", 'playlist.save_tooltip', 'playlist.action_save', self.save_playlist),
        ("📂", 'playlist.load_tooltip', 'playlist.action_load', self.load_playlist_dialog),
        ("📚", 'playlist.bulk_import_tooltip', 'playlist.action_bulk', self.import_songs_bulk),
    ]
    lite_action_row = None
    for index, (symbol, tip_key, label_key, callback) in enumerate(playlist_actions):
        button = self._icon_btn(symbol, tip_key)
        button.clicked.connect(callback)
        if build_flavor == "lite":
            button.setText(translate(label_key))
            button.setFixedSize(96, 32)
            self._i18n_widgets.setdefault(label_key, []).append(('text', button))
            if index % 3 == 0:
                lite_action_row = QtWidgets.QHBoxLayout()
                lite_action_row.setSpacing(5)
                pl_btns.addLayout(lite_action_row)
            lite_action_row.addWidget(button)
        else:
            pl_btns.addWidget(button)
    self.publish_song_btn = self._icon_btn("☁", 'playlist.publish_tooltip')
    self.publish_song_btn.clicked.connect(self.publish_selected_song)
    if build_flavor == "lite":
        self.publish_song_btn.hide()
    else:
        pl_btns.addWidget(self.publish_song_btn)
    pl_btns.addStretch()
    local_layout.addLayout(pl_btns)
    if build_flavor == "lite":
        lite_import_row = QtWidgets.QHBoxLayout()
        self.lite_vp_button = self._tr_btn('playlist.open_shared', lite_import_row)
        self.lite_vp_button.clicked.connect(self.open_shared_catalog)
        self.lite_clipboard_button = self._tr_btn('playlist.import_clipboard', lite_import_row)
        self.lite_clipboard_button.clicked.connect(self.import_shared_song_from_clipboard)
        local_layout.addLayout(lite_import_row)
    self.playlist_tabs.addTab(local_page, translate('playlist.local_tab'))

    shared_page = QtWidgets.QWidget()
    shared_layout = QtWidgets.QVBoxLayout(shared_page)
    shared_layout.setContentsMargins(8, 8, 8, 8)
    shared_layout.setSpacing(8)
    shared_intro = self._lbl(
        'playlist.shared_intro',
        shared_layout,
        obj_name='status_normal',
    )
    shared_intro.setWordWrap(True)

    search_row = QtWidgets.QHBoxLayout()
    self.shared_search_type = QtWidgets.QComboBox()
    self._fill_shared_search_types()
    self.shared_search_type.setMinimumWidth(128)
    search_row.addWidget(self.shared_search_type)

    self.shared_search_input = QtWidgets.QLineEdit()
    self.shared_search_input.setPlaceholderText(translate('playlist.shared_search_placeholder'))
    self._i18n_widgets.setdefault(
        'playlist.shared_search_placeholder', []
    ).append(('placeholder', self.shared_search_input))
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
        translate('playlist.shared_name_placeholder')
    )
    self._i18n_widgets.setdefault(
        'playlist.shared_name_placeholder', []
    ).append(('placeholder', self.shared_song_name_input))
    shared_layout.addWidget(self.shared_song_name_input)

    shared_buttons = QtWidgets.QHBoxLayout()
    shared_buttons.setSpacing(6)
    self.open_shared_btn = self._tr_btn(
        'playlist.open_shared', shared_buttons
    )
    self.open_shared_btn.clicked.connect(self.open_shared_catalog)
    self.add_shared_btn = self._tr_btn(
        'playlist.add_shared_selected', shared_buttons
    )
    self.add_shared_btn.clicked.connect(self.add_shared_selected_to_local)
    self.add_clipboard_btn = self._tr_btn(
        'playlist.import_clipboard', shared_buttons
    )
    self.add_clipboard_btn.clicked.connect(
        self.import_shared_song_from_clipboard
    )
    self.refresh_shared_btn = self._tr_btn(
        'playlist.refresh_online', shared_buttons
    )
    self.refresh_shared_btn.clicked.connect(
        self.refresh_online_shared_catalog
    )
    shared_layout.addLayout(shared_buttons)

    shared_note = self._lbl(
        'playlist.shared_api_note',
        shared_layout,
        obj_name='status_normal',
    )
    shared_note.setWordWrap(True)

    self.playlist_tabs.addTab(shared_page, translate('playlist.shared_tab'))
    self.playlist_tabs.currentChanged.connect(self._on_playlist_tab_changed)
    left.addWidget(self.playlist_tabs, 1)

    left_row_a = QtWidgets.QHBoxLayout()
    self.manage_btn = self._tr_btn('playlist.manage_recordings')
    self.manage_btn.clicked.connect(self.open_recordings_manager)
    left_row_a.addWidget(self.manage_btn)
    self.overlay_btn = self._tr_btn('playlist.overlay')
    self.overlay_btn.clicked.connect(self.toggle_overlay)
    left_row_a.addWidget(self.overlay_btn)
    left.addLayout(left_row_a)

    left_row_b = QtWidgets.QHBoxLayout()
    self.history_btn = self._tr_btn('playlist.history')
    self.history_btn.clicked.connect(self.open_history)
    left_row_b.addWidget(self.history_btn)
    self.hotkeys_btn = self._tr_btn('playlist.hotkeys')
    self.hotkeys_btn.clicked.connect(self.open_hotkeys)
    left_row_b.addWidget(self.hotkeys_btn)
    left.addLayout(left_row_b)

    self.converter_btn = self._tr_btn('converter.open', left)
    self.converter_btn.clicked.connect(self.open_converter)

    right_panel = QtWidgets.QWidget(body)
    right_panel.setMinimumWidth(360)
    right = QtWidgets.QVBoxLayout(right_panel)
    right.setContentsMargins(0, 0, 0, 0)
    right.setSpacing(8)
    self._lbl('player.section', right, obj_name='section_label')
    self.song_input = QtWidgets.QTextEdit()
    self.song_input.setPlaceholderText(translate('player.input_placeholder'))
    self.song_input.setFixedHeight(60)
    self._i18n_widgets.setdefault('player.input_placeholder', []).append(('placeholder', self.song_input))
    right.addWidget(self.song_input)
    self.song_display = QtWidgets.QTextEdit()
    self.song_display.setObjectName("song_display")
    self.song_display.setReadOnly(True)
    self.song_display.setFixedHeight(76)
    right.addWidget(self.song_display)

    notes_tools = QtWidgets.QHBoxLayout()
    self.edit_notes_btn = self._tr_btn("player.edit_notes", notes_tools)
    self.edit_notes_btn.clicked.connect(self.open_song_notes_editor)
    notes_tools.addStretch()
    right.addLayout(notes_tools)

    transport = QtWidgets.QHBoxLayout(); transport.setSpacing(6)
    self.play_btn = HoverButton("▶")
    self.play_btn.setProperty("role", "primary")
    self.play_btn.setFixedHeight(36); self.play_btn.setMinimumWidth(100)
    self.play_btn.setToolTip(translate('player.start_tooltip'))
    self._i18n_widgets.setdefault('player.start_tooltip', []).append(('tooltip', self.play_btn))
    self.play_btn.clicked.connect(self.toggle_play)
    transport.addWidget(self.play_btn)

    self.freeze_btn = HoverButton("❄ " + translate("player.freeze_label"))
    self.freeze_btn.setProperty("role", "icon")
    self.freeze_btn.setFixedHeight(36)
    self.freeze_btn.setCheckable(True)
    self.freeze_btn.setToolTip(translate("player.freeze_tooltip"))
    self.freeze_btn.setStatusTip(translate("player.freeze_tooltip"))
    self.freeze_btn.setAccessibleName(translate("player.freeze_tooltip"))
    self.freeze_btn.toggled.connect(self._on_freeze_toggled)
    transport.addWidget(self.freeze_btn)

    self.rec_btn = QtWidgets.QPushButton("●")
    self.rec_btn.setProperty("role", "icon")
    self.rec_btn.setFixedHeight(36); self.rec_btn.setMinimumWidth(110)
    self.rec_btn.setToolTip(translate('player.record_tooltip'))
    self._i18n_widgets.setdefault('player.record_tooltip', []).append(('tooltip', self.rec_btn))
    self.rec_btn.clicked.connect(self.toggle_recording)
    transport.addWidget(self.rec_btn)

    self.playback_btn = HoverButton("🎵 " + translate("player.btn_playback"))
    self.playback_btn.setProperty("role", "icon")
    self.playback_btn.setFixedHeight(36)
    self.playback_btn.setToolTip(translate('player.playback_tooltip'))
    self.playback_btn.setStatusTip(translate('player.playback_tooltip'))
    self.playback_btn.setAccessibleName(translate('player.playback_tooltip'))
    self._i18n_widgets.setdefault('player.playback_tooltip', []).append(('tooltip', self.playback_btn))
    self.playback_btn.clicked.connect(self.load_and_play)
    transport.addWidget(self.playback_btn)

    self.stop_btn = HoverButton("■ " + translate("player.btn_stop_playback"))
    self.stop_btn.setProperty("role", "icon")
    self.stop_btn.setFixedHeight(36)
    self.stop_btn.setToolTip(translate('player.stop_playback_tooltip'))
    self.stop_btn.setStatusTip(translate('player.stop_playback_tooltip'))
    self.stop_btn.setAccessibleName(translate('player.stop_playback_tooltip'))
    self._i18n_widgets.setdefault('player.stop_playback_tooltip', []).append(('tooltip', self.stop_btn))
    self.stop_btn.clicked.connect(self.bot.stop_playback)
    self.stop_btn.hide()
    transport.addWidget(self.stop_btn)

    self.pause_btn = HoverButton("⏸")
    self.pause_btn.setProperty("role", "icon")
    self.pause_btn.setFixedHeight(36); self.pause_btn.setMinimumWidth(110)
    self.pause_btn.setToolTip(translate('player.pause_tooltip'))
    self.pause_btn.setStatusTip(translate('player.pause_tooltip'))
    self.pause_btn.setAccessibleName(translate('player.pause_tooltip'))
    self._i18n_widgets.setdefault('player.pause_tooltip', []).append(('tooltip', self.pause_btn))
    self.pause_btn.clicked.connect(self.bot.toggle_playback_pause)
    self.pause_btn.hide()
    transport.addWidget(self.pause_btn)

    self.next_song_btn = self._icon_btn("⏭", 'player.next_song_tooltip', size=36)
    self.next_song_btn.setAccessibleName(translate('player.next_song_tooltip'))
    self.next_song_btn.setStatusTip(translate('player.next_song_tooltip'))
    self.next_song_btn.clicked.connect(lambda: (self.bot.next_song(), self.refresh()))
    transport.addWidget(self.next_song_btn)
    self.next_mode_btn = self._icon_btn("🔀", 'player.next_mode_tooltip', size=36)
    self.next_mode_btn.setAccessibleName(translate('player.next_mode_tooltip'))
    self.next_mode_btn.setStatusTip(translate('player.next_mode_tooltip'))
    self.next_mode_btn.clicked.connect(self.next_mode)
    transport.addWidget(self.next_mode_btn)
    transport.addStretch()
    right.addLayout(transport)

    self.tabs = QtWidgets.QTabWidget()
    self.tabs.addTab(build_settings_tab(self, translate=translate), translate('settings.tab_params'))
    self.tabs.addTab(build_midi_tab(self, translate=translate), translate('settings.tab_midi'))
    right.addWidget(self.tabs, 1)

    # A splitter makes the playlist and player independently resizable.
    # The right-hand player receives more space by default, while the
    # minimum widths keep controls readable on compact desktop windows.
    self.main_splitter = QtWidgets.QSplitter(
        QtCore.Qt.Orientation.Horizontal, body
    )
    self.main_splitter.setHandleWidth(6)
    self.main_splitter.setChildrenCollapsible(False)
    self.main_splitter.addWidget(left_panel)
    self.main_splitter.addWidget(right_panel)
    self.main_splitter.setStretchFactor(0, 3)
    self.main_splitter.setStretchFactor(1, 5)
    self.main_splitter.setSizes([380, 620])
    bl.addWidget(self.main_splitter, 1)
    root.addWidget(body, 1)

    sb = QtWidgets.QFrame(); sb.setFixedHeight(26)
    sbl = QtWidgets.QHBoxLayout(sb); sbl.setContentsMargins(18, 0, 18, 0)
    self.status_label = QtWidgets.QLabel(translate('status.idle'))
    self.status_label.setObjectName("status_accent")
    sbl.addWidget(self.status_label)
    self.mode_lbl = QtWidgets.QLabel(""); self.mode_lbl.setObjectName("status_normal")
    sbl.addWidget(self.mode_lbl)
    self.tr_lbl = QtWidgets.QLabel(""); self.tr_lbl.setObjectName("status_normal")
    sbl.addWidget(self.tr_lbl)
    self.spd_lbl = QtWidgets.QLabel(""); self.spd_lbl.setObjectName("status_normal")
    sbl.addWidget(self.spd_lbl)
    self.auto_lbl = QtWidgets.QLabel(""); self.auto_lbl.setObjectName("status_normal")
    sbl.addWidget(self.auto_lbl)
    sbl.addStretch()
    self.pos_lbl = QtWidgets.QLabel("0/0"); self.pos_lbl.setObjectName("status_pos")
    sbl.addWidget(self.pos_lbl)
    root.addWidget(sb)

    self.hint = self._lbl('help.text', obj_name='status_normal')
    self.hint.setContentsMargins(18, 3, 18, 8)
    self.hint.setWordWrap(True)
    root.addWidget(self.hint)
    self._configure_edition_ui()

