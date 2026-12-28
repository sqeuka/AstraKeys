from __future__ import annotations

import subprocess
import sys

import pytest

from astrakeys_ui.theme_engine import (
    BUILTIN_THEME_KEYS,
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
    restore_theme_preferences,
    set_current_theme_key,
)


def _relative_luminance(color):
    channels = [
        int(color[index:index + 2], 16) / 255
        for index in (1, 3, 5)
    ]
    linear = [
        channel / 12.92
        if channel <= 0.04045
        else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return (
        0.2126 * linear[0]
        + 0.7152 * linear[1]
        + 0.0722 * linear[2]
    )


def _contrast_ratio(first, second):
    luminance_first = _relative_luminance(first)
    luminance_second = _relative_luminance(second)
    lighter = max(luminance_first, luminance_second)
    darker = min(luminance_first, luminance_second)
    return (lighter + 0.05) / (darker + 0.05)


def test_light_palette_maintains_readable_text_and_accent_contrast():
    theme = THEMES["light"]
    light_surfaces = (
        "bg", "bg_alt", "panel", "panel_alt", "input"
    )
    for field in ("text", "text_muted", "text_dim", "accent", "accent_hover", "success", "danger", "danger_hover"):
        for surface in light_surfaces:
            assert _contrast_ratio(theme[field], theme[surface]) >= 4.5, (
                field,
                surface,
            )

    assert _contrast_ratio(theme["accent_text"], theme["accent"]) >= 4.5
    assert _contrast_ratio(theme["accent_text"], theme["accent_hover"]) >= 4.5
    assert _contrast_ratio(theme["danger"], theme["panel_alt"]) >= 4.5
    assert _contrast_ratio("#fffdf8", theme["danger"]) >= 4.5


def test_builtin_palettes_have_a_complete_stylesheet_contract():
    required = {
        "bg", "bg_alt", "panel", "panel_alt", "input", "text", "text_muted",
        "text_dim", "accent", "accent_hover", "accent_press", "accent_text",
        "accent_soft", "border", "border_accent", "danger", "danger_hover",
        "success", "selection", "scrollbar", "scrollbar_hover",
    }

    assert BUILTIN_THEME_KEYS == ("gold", "graphite", "light")
    assert set(BUILTIN_THEME_KEYS).issubset(THEMES)
    assert {
        "gold": ("#d4af37", "#0a0a0a"),
        "graphite": ("#c49a6c", "#17191b"),
        "light": ("#4a6e5d", "#f4f1e9"),
    } == {
        key: (THEMES[key]["accent"], THEMES[key]["bg"])
        for key in BUILTIN_THEME_KEYS
    }
    for theme in THEMES.values():
        assert required.issubset(theme)
        stylesheet = build_qss(theme)
        assert "QWidget {" in stylesheet
        assert 'QPushButton[role="nav"]' in stylesheet
        assert 'QPushButton[role="nav_active"]' in stylesheet
        assert "QWidget#playlist_panel" in stylesheet
        assert "QWidget#player_panel" in stylesheet
        assert 'QPushButton[role="home_card"]' in stylesheet
        assert "min-height: 126px;" in stylesheet
        assert "min-width: 270px;" in stylesheet
        assert theme["accent"] in stylesheet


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
        set_calls = 0

        def styleSheet(self):
            return self.stylesheet or ""

        def setStyleSheet(self, stylesheet):
            self.stylesheet = stylesheet
            self.set_calls += 1

    application = FakeApplication()
    apply_theme(application)
    assert application.stylesheet == build_qss(get_theme())
    assert application.set_calls == 1

    # Reapplying an unchanged palette should not trigger another Qt repolish.
    apply_theme(application)
    assert application.set_calls == 1


def test_theme_engine_imports_without_qt_or_application_composition():
    script = (
        "import sys; "
        "import astrakeys_ui.theme_engine; "
        "assert 'AstraKeys' not in sys.modules; "
        "assert 'PyQt6' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", script], check=True)


def test_custom_theme_registration_cannot_overwrite_builtin_palettes():
    original = dict(THEMES["gold"])
    replacement = _mk_theme(
        "gold", "theme.gold", True,
        "#000000", "#111111", "#222222", "#333333", "#444444",
        "#ffffff", "#bbbbbb", "#888888",
        "#ff00ff", "#ff55ff", "#cc00cc", "#000000", "#555555",
    )
    with pytest.raises(ValueError, match="built-in"):
        register_theme(replacement)
    assert THEMES["gold"] == original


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



def test_custom_theme_is_not_added_to_the_builtin_cycle():
    assert "custom" not in BUILTIN_THEME_KEYS
    assert "gold" in BUILTIN_THEME_KEYS



@pytest.mark.parametrize(
    ("legacy_key", "expected"),
    [
        ("gold", "gold"),
        ("mono", "gold"),
        ("sand", "light"),
        ("blue", "graphite"),
        ("purple", "graphite"),
        ("green", "graphite"),
        ("pink", "graphite"),
        ("red", "graphite"),
        ("cyan", "graphite"),
        ("orange", "graphite"),
        ("custom", "graphite"),
        ("unknown", "graphite"),
    ],
)
def test_legacy_theme_keys_migrate_to_one_of_three_official_palettes(
    legacy_key, expected
):
    previous_key = get_current_theme_key()
    try:
        assert restore_theme_preferences({"theme": legacy_key}) == expected
        assert get_current_theme_key() == expected
    finally:
        restore_theme_preferences({"theme": previous_key})


def test_legacy_custom_palette_data_is_ignored_and_migrated_to_graphite():
    previous_key = get_current_theme_key()
    custom = _mk_theme(
        "custom", "theme_custom.title", True,
        "#101820", "#182430", "#202e3a", "#293b49", "#223340",
        "#f3f6fa", "#b3c0cc", "#71808d",
        "#42a5f5", "#64b5f6", "#1e88e5", "#07111b", "#38546a",
    )
    try:
        assert restore_theme_preferences({
            "theme": "custom",
            "custom_theme": custom,
        }) == "graphite"
        assert get_theme() is THEMES["graphite"]
    finally:
        restore_theme_preferences({"theme": previous_key})
