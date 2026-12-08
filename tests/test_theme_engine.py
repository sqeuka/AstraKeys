from __future__ import annotations

import subprocess
import sys

import pytest

from astrakeys_ui.theme_engine import (
    THEMES,
    _lerp_rgba,
    _mk_theme,
    _parse_color,
    _rgba_to_str,
    _to_rgba,
    apply_theme,
    build_qss,
    get_current_theme_key,
    get_theme,
    register_theme,
    set_current_theme_key,
)


def test_builtin_palettes_have_a_complete_stylesheet_contract():
    required = {
        "bg", "bg_alt", "panel", "panel_alt", "input", "text", "text_muted",
        "text_dim", "accent", "accent_hover", "accent_press", "accent_text",
        "accent_soft", "border", "border_accent", "danger", "danger_hover",
        "success", "selection", "scrollbar", "scrollbar_hover",
    }

    from astrakeys_ui.theme_engine import _BUILTIN_THEME_KEYS

    assert _BUILTIN_THEME_KEYS == {"original", "graphite", "light"}
    assert set(THEMES) == {"original", "graphite", "light"}
    for theme in THEMES.values():
        assert required.issubset(theme)
        stylesheet = build_qss(theme)
        assert "QWidget {" in stylesheet
        assert theme["accent"] in stylesheet


def test_three_builtin_palettes_match_the_requested_color_directions():
    original = THEMES["original"]
    assert original["bg"] == "#000000"
    assert original["accent"] == "#d4af37"
    assert original["is_dark"] is True

    graphite = THEMES["graphite"]
    assert graphite["bg"] == "#17191c"
    assert graphite["accent"] == "#c49a6c"
    assert graphite["is_dark"] is True

    light = THEMES["light"]
    assert light["bg"] == "#f5f2ea"
    assert light["accent"] == "#4f8d7e"
    assert light["is_dark"] is False
    for theme in (original, graphite, light):
        stylesheet = build_qss(theme)
        assert theme["accent"] in stylesheet
        assert "QWidget {" in stylesheet


@pytest.mark.parametrize(
    ("legacy_key", "expected"),
    [
        ("gold", "original"),
        ("mono", "original"),
        ("sand", "light"),
        ("blue", "graphite"),
        ("purple", "graphite"),
        ("custom", "graphite"),
    ],
)
def test_legacy_saved_palette_names_migrate_to_one_of_three_themes(legacy_key, expected):
    previous = get_current_theme_key()
    try:
        assert set_current_theme_key(legacy_key) == expected
        assert get_current_theme_key() == expected
        assert get_theme() is THEMES[expected]
    finally:
        set_current_theme_key(previous)

def test_theme_selection_rejects_unknown_keys_and_restores_previous_theme():
    previous = get_current_theme_key()
    with pytest.raises(ValueError):
        set_current_theme_key("missing-theme")

    try:
        assert set_current_theme_key("graphite") == "graphite"
        assert get_current_theme_key() == "graphite"
        assert get_theme() is THEMES["graphite"]
    finally:
        set_current_theme_key(previous)


def test_custom_theme_registration_validates_the_palette_contract():
    theme = _mk_theme(
        "test-custom", "theme.test_custom", True,
        "#0a0a0a", "#0f0f0f", "#151515", "#1c1c1c", "#181818",
        "#f5f3f1", "#8a8a8a", "#5a5a5a",
        "#d4af37", "#ffd86a", "#b8942a", "#0a0a0a", "#262626",
    )
    try:
        registered = register_theme(theme)
        assert registered is THEMES["test-custom"]
        assert registered["overlay_highlight"] == "rgba(212,175,55,0.350)"
    finally:
        THEMES.pop("test-custom", None)

    with pytest.raises(ValueError, match="missing required fields"):
        register_theme({"key": "incomplete"})


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("#abc", (170, 187, 204, 255)),
        ("#aabbcc", (170, 187, 204, 255)),
        ("rgb(10, 20, 30)", (10, 20, 30, 255)),
        ("rgba(10, 20, 30, 0.5)", (10, 20, 30, 127)),
        ("rgba(300, -5, 30, 2)", (255, 0, 30, 255)),
        ("not-a-color", (255, 255, 255, 255)),
        ("#12", (255, 255, 255, 255)),
        ("rgba(1, 2, nan, 0.5)", (255, 255, 255, 255)),
    ],
)
def test_color_parser_handles_valid_and_malformed_values(value, expected):
    assert _parse_color(value) == expected


def test_rgba_helpers_clamp_alpha_and_interpolation_progress():
    assert _to_rgba("#abc", 2) == "rgba(170,187,204,1.000)"
    assert _to_rgba("#abc", -1) == "rgba(170,187,204,0.000)"
    assert _lerp_rgba((0, 10, 20, 30), (100, 110, 120, 130), 0.5) == (
        50.0, 60.0, 70.0, 80.0
    )
    assert _lerp_rgba((0, 0, 0, 0), (100, 100, 100, 100), 2) == (
        100.0, 100.0, 100.0, 100.0
    )
    assert _rgba_to_str((255, 128, 0, 255)) == "#ff8000"
    assert _rgba_to_str((255, 128, 0, 128)) == "rgba(255,128,0,0.502)"


def test_stylesheet_contains_quiet_navigation_and_player_surface_states():
    stylesheet = build_qss(get_theme())

    assert 'QPushButton[role="navigation"]' in stylesheet
    assert 'QPushButton[role="navigation"]:checked' in stylesheet
    assert 'QPushButton[role="secondary"]:checked' in stylesheet
    assert "QFrame#transport_panel" in stylesheet
    assert "QProgressBar#playback_progress" in stylesheet
    assert "QWidget#player_content" in stylesheet
    assert "QFrame#trainer_card" in stylesheet
    assert "QFrame#trainer_target" in stylesheet
    assert "QLabel#trainer_target_note" in stylesheet
    assert "QLabel#status_success" in stylesheet
    assert "QLabel#status_error" in stylesheet
    assert "QFrame#statusbar" in stylesheet


def test_stylesheet_contains_only_one_menu_rule_set():
    stylesheet = build_qss(get_theme())
    assert stylesheet.count("QMenu {") == 1
    assert stylesheet.count("QMenu::item {") == 1
    assert stylesheet.count("QMenu::item:selected {") == 1
    assert stylesheet.count("QMenu::separator {") == 1


def test_apply_theme_is_safe_without_a_live_application():
    apply_theme(None)

    class FakeApplication:
        stylesheet = None

        def setStyleSheet(self, stylesheet):
            self.stylesheet = stylesheet

    application = FakeApplication()
    apply_theme(application)
    assert application.stylesheet == build_qss(get_theme())


def test_theme_engine_imports_without_qt_or_application_composition():
    script = (
        "import sys; "
        "import astrakeys_ui.theme_engine; "
        "assert 'AstraKeys' not in sys.modules; "
        "assert 'PyQt6' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", script], check=True)


def test_custom_theme_registration_cannot_overwrite_builtin_palettes():
    original = dict(THEMES["original"])
    replacement = _mk_theme(
        "original", "theme.original", True,
        "#000000", "#111111", "#222222", "#333333", "#444444",
        "#ffffff", "#bbbbbb", "#888888",
        "#ff00ff", "#ff55ff", "#cc00cc", "#000000", "#555555",
    )
    with pytest.raises(ValueError, match="built-in"):
        register_theme(replacement)
    assert THEMES["original"] == original


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("accent", "not-a-color"),
        ("bg", "#12"),
        ("overlay_bg", "rgba(1,2,3,2)"),
        ("border", "rgb(0,nan,20)"),
    ],
)
def test_custom_theme_registration_rejects_malformed_colors(field, value):
    theme = _mk_theme(
        "test-invalid", "theme.test_invalid", True,
        "#0a0a0a", "#0f0f0f", "#151515", "#1c1c1c", "#181818",
        "#f5f3f1", "#8a8a8a", "#5a5a5a",
        "#d4af37", "#ffd86a", "#b8942a", "#0a0a0a", "#262626",
    )
    theme[field] = value
    with pytest.raises(ValueError, match="valid hex, rgb or rgba"):
        register_theme(theme)


def test_custom_theme_registration_accepts_updates_to_user_palette_but_not_invalid_keys():
    previous = THEMES.get("custom")
    theme = _mk_theme(
        "custom", "theme_custom.title", True,
        "#0a0a0a", "#0f0f0f", "#151515", "#1c1c1c", "#181818",
        "#f5f3f1", "#8a8a8a", "#5a5a5a",
        "#d4af37", "#ffd86a", "#b8942a", "#0a0a0a", "#262626",
    )
    try:
        registered = register_theme(theme)
        updated = dict(registered, accent="#00ff00")
        assert register_theme(updated)["accent"] == "#00ff00"
        with pytest.raises(ValueError, match="lowercase identifier"):
            register_theme(dict(updated, key="Bad Key"))
    finally:
        if previous is None:
            THEMES.pop("custom", None)
        else:
            THEMES["custom"] = previous
