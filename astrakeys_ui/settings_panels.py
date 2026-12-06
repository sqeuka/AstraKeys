"""Composable builders for AstraKeys settings and MIDI tabs."""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets


def build_settings_tab(host, *, translate):
    """Build the playback/settings tab on the supplied main-window host."""
    w = QtWidgets.QWidget()
    v = QtWidgets.QVBoxLayout(w)
    v.setContentsMargins(16, 14, 16, 14); v.setSpacing(8)
    row = QtWidgets.QHBoxLayout()
    host._lbl('settings.mode_label', row)
    host.mode_combo = QtWidgets.QComboBox()
    host.mode_combo.addItems([translate('settings.mode1'), translate('settings.mode2')])
    host.mode_combo.setCurrentIndex(host.bot.mode - 1)
    host.mode_combo.currentIndexChanged.connect(host.mode_changed)
    row.addWidget(host.mode_combo, 1)
    v.addLayout(row)
    host.min_slider, host.min_lbl = host._slider_row(v, 'settings.min_delay', 0, 200,
                                                        host.bot.min_note_delay, host.min_delay_changed)
    host.max_slider, host.max_lbl = host._slider_row(v, 'settings.max_delay', 0, 500,
                                                        host.bot.max_note_delay, host.max_delay_changed)
    host.game_mistakes_check = host._tr_chk('settings.game_mistakes', v)
    host.game_mistakes_check.setChecked(host.bot.game_mistakes_enabled)
    host.game_mistakes_check.toggled.connect(host._on_game_mistakes_toggled)
    host.mistakes_hint = host._lbl(
        'settings.game_mistakes_hint', v, obj_name='status_normal'
    )
    host.mistakes_hint.setWordWrap(True)
    host.mistake_slider, host.mistake_percent_lbl = host._slider_row(
        v,
        'settings.mistake_percent',
        0,
        100,
        host.bot.game_mistake_percent,
        host._on_game_mistake_percent_changed,
    )
    host.mistake_percent_lbl.setText(f"{host.bot.game_mistake_percent}%")
    host._update_game_mistakes_ui()
    spd_row = QtWidgets.QHBoxLayout()
    host._lbl('settings.speed', spd_row, min_width=180)
    host.speed_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
    host.speed_slider.setRange(50, 200)
    host.speed_slider.setValue(int(host.bot.speed * 100))
    host.speed_slider.valueChanged.connect(host._on_speed_changed)
    spd_row.addWidget(host.speed_slider, 1)
    host.speed_lbl = QtWidgets.QLabel(f"{host.bot.speed:.2f}×")
    host.speed_lbl.setMinimumWidth(60)
    spd_row.addWidget(host.speed_lbl)
    v.addLayout(spd_row)
    pedal_bpm_row = QtWidgets.QHBoxLayout()
    host.play_with_pedal_check = host._tr_chk(
        'audio.play_with_pedal', pedal_bpm_row
    )
    host.play_with_pedal_check.setChecked(
        not bool(host.bot.auto_play_no_pedal)
    )
    host.play_with_pedal_check.toggled.connect(
        host._on_play_with_pedal_toggled
    )

    host.bpm_controls_widget = QtWidgets.QWidget()
    bpm_layout = QtWidgets.QHBoxLayout(host.bpm_controls_widget)
    bpm_layout.setContentsMargins(0, 0, 0, 0)
    bpm_layout.setSpacing(6)
    host._lbl('settings.bpm', bpm_layout, min_width=88)
    host.bpm_spin = QtWidgets.QSpinBox()
    host.bpm_spin.setRange(1, 1000)
    host.bpm_spin.setValue(host.bot.bpm)
    host.bpm_spin.setMaximumWidth(92)
    host.bpm_spin.valueChanged.connect(host._on_bpm_changed)
    bpm_layout.addWidget(host.bpm_spin)
    host.bpm_lbl = QtWidgets.QLabel("")
    host.bpm_lbl.setMinimumWidth(112)
    bpm_layout.addWidget(host.bpm_lbl)
    pedal_bpm_row.addWidget(host.bpm_controls_widget, 1)
    v.addLayout(pedal_bpm_row)
    host._refresh_bpm_label(host.bot.bpm)
    host._update_pedal_bpm_visibility()
    host.audio_enable_check = host._tr_chk('settings.speaker_enable', v)
    host.audio_enable_check.setChecked(host.bot.audio_enabled)
    host.audio_enable_check.toggled.connect(host._on_audio_toggle)
    row2 = QtWidgets.QHBoxLayout()
    u = host._tr_btn('settings.update_btn', row2)
    u.clicked.connect(host.gui_update_client)
    p = host._tr_btn('settings.pedal_btn', row2)
    p.clicked.connect(host.open_pedal_settings)
    row2.addStretch()
    v.addLayout(row2)
    v.addStretch()
    return w



def build_midi_tab(host, *, translate):
    """Build the MIDI-device tab on the supplied main-window host."""
    w = QtWidgets.QWidget()
    v = QtWidgets.QVBoxLayout(w)
    v.setContentsMargins(16, 14, 16, 14); v.setSpacing(10)
    host.midi_enable_check = host._tr_chk('midi.enable', v)
    host.midi_enable_check.setChecked(host.bot.midi_out_enabled)
    host.midi_enable_check.toggled.connect(host._on_midi_toggle)
    row = QtWidgets.QHBoxLayout()
    host._lbl('midi.port', row)
    host.midi_port_combo = QtWidgets.QComboBox()
    row.addWidget(host.midi_port_combo, 1)
    ref = host._icon_btn("⟳", 'midi.refresh_tooltip'); ref.clicked.connect(host._refresh_midi_ports)
    row.addWidget(ref)
    v.addLayout(row)
    test = host._tr_btn('midi.test', v); test.clicked.connect(host._midi_test)
    host.midi_status_label = QtWidgets.QLabel(translate('midi.no_ports'))
    host.midi_status_label.setObjectName("status_normal")
    v.addWidget(host.midi_status_label)
    hint = host._lbl('midi.hint', v, obj_name='status_normal'); hint.setWordWrap(True)
    v.addStretch()
    return w

