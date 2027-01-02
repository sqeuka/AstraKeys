"""Palette catalog and Qt stylesheet generation for AstraKeys.

The module is intentionally independent from the application composition root
and PyQt so palette data and color behavior can be tested in isolation.
"""

import math
import re
from collections.abc import Mapping

# ═══════════════════════════════════════════════════════════════════
#                            THEMES
# ═══════════════════════════════════════════════════════════════════

def _parse_hex_rgb(value):
    if not isinstance(value, str):
        raise TypeError("hex color must be a string")
    normalized = value.strip().lstrip("#")
    if len(normalized) == 3:
        normalized = "".join(char * 2 for char in normalized)
    if len(normalized) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", normalized):
        raise ValueError(f"invalid hex color: {value!r}")
    return tuple(int(normalized[index:index + 2], 16) for index in (0, 2, 4))


def _to_rgba(hex_color, alpha):
    red, green, blue = _parse_hex_rgb(hex_color)
    alpha_value = float(alpha)
    if not math.isfinite(alpha_value):
        raise ValueError("alpha must be finite")
    alpha_value = max(0.0, min(1.0, alpha_value))
    return f"rgba({red},{green},{blue},{alpha_value:.3f})"



def _mk_theme(key, name_key, is_dark, bg, bg_alt, panel, panel_alt, inp,
                text, text_muted, text_dim, accent, accent_hover, accent_press,
                accent_text, border, danger="#e05a4d", danger_hover="#ff6a5d",
                success="#5cb85c"):
    return {
        "key": key, "name_key": name_key, "is_dark": is_dark,
        "bg": bg, "bg_alt": bg_alt,
        "panel": panel, "panel_alt": panel_alt, "input": inp,
        "text": text, "text_muted": text_muted, "text_dim": text_dim,
        "accent": accent, "accent_hover": accent_hover, "accent_press": accent_press,
        "accent_text": accent_text,
        "accent_soft": _to_rgba(accent, 0.10),
        "border": border, "border_accent": _to_rgba(accent, 0.30),
        "danger": danger, "danger_hover": danger_hover, "success": success,
        "selection": _to_rgba(accent, 0.22),
        "scrollbar": panel_alt, "scrollbar_hover": border,
        "overlay_bg": bg, "overlay_text": accent_hover,
        "overlay_accent": accent, "overlay_highlight": _to_rgba(accent, 0.35),
    }


THEMES = {
    "gold": _mk_theme("gold", "theme.gold", True,
        "#0a0a0a", "#0f0f0f", "#151515", "#1c1c1c", "#181818",
        "#f5f3f1", "#8a8a8a", "#5a5a5a",
        "#d4af37", "#ffd86a", "#b8942a", "#0a0a0a", "#262626"),
    "sand": _mk_theme("sand", "theme.sand", False,
        "#f5efe1", "#ece4d0", "#ffffff", "#faf6ec", "#ffffff",
        "#2b2418", "#7c7160", "#ab9f88",
        "#a67c00", "#c99612", "#8a6508", "#ffffff", "#e6dcc3"),
    "blue": _mk_theme("blue", "theme.blue", True,
        "#08121e", "#0b1824", "#0f1e2e", "#142838", "#101f2d",
        "#e8f2ff", "#7a90a8", "#4a5d72",
        "#4ea3ff", "#82c0ff", "#2d7ed4", "#001018", "#1a2e44"),
    "purple": _mk_theme("purple", "theme.purple", True,
        "#100a1e", "#160f28", "#1d1433", "#241a40", "#1a1230",
        "#f0e8ff", "#9488b0", "#5e5578",
        "#a060ff", "#c896ff", "#7d3fd8", "#0a0618", "#2a1f4a"),
    "green": _mk_theme("green", "theme.green", True,
        "#081410", "#0c1c16", "#10281e", "#163428", "#122c22",
        "#e8fff0", "#80a890", "#4a6a58",
        "#4dcc80", "#80e8a0", "#2da060", "#041810", "#1c3e30"),
    "pink": _mk_theme("pink", "theme.pink", True,
        "#1a0812", "#240c1a", "#2e1022", "#3a162c", "#2a0e20",
        "#ffe8f2", "#b088a0", "#755868",
        "#ff5ca8", "#ff8cc4", "#d43a82", "#180610", "#3e1a2e"),
    "red": _mk_theme("red", "theme.red", True,
        "#1a0808", "#240c0c", "#2e1010", "#3a1616", "#2a0e0e",
        "#ffe8e8", "#b08888", "#755858",
        "#ff5050", "#ff8080", "#d43030", "#180404", "#3e1a1a"),
    "cyan": _mk_theme("cyan", "theme.cyan", True,
        "#081618", "#0c1c20", "#10282e", "#163438", "#122c30",
        "#e8feff", "#80a8b0", "#4a6870",
        "#3cd0e0", "#70e8f0", "#20a0b0", "#041418", "#1c3a3e"),
    "orange": _mk_theme("orange", "theme.orange", True,
        "#1a1008", "#24160c", "#2e1c10", "#3a2416", "#2a1a0e",
        "#ffeee0", "#b09880", "#756858",
        "#ff8c30", "#ffb060", "#d46a10", "#180c04", "#3e2818"),
    "mono": _mk_theme("mono", "theme.mono", True,
        "#0a0a0a", "#101010", "#161616", "#1e1e1e", "#181818",
        "#f0f0f0", "#909090", "#606060",
        "#d0d0d0", "#ffffff", "#a8a8a8", "#0a0a0a", "#282828"),
}

THEMES["graphite"] = _mk_theme(
    "graphite", "theme.graphite", True,
    "#11110f", "#191815", "#211f1a", "#2b2821", "#201e19",
    "#f3ede2", "#b2a58f", "#786f60",
    "#c49a63", "#dbb783", "#a77a45", "#17130e", "#40382d",
)
THEMES["light"] = _mk_theme(
    "light", "theme.light", False,
    "#f6f5f0", "#efeee7", "#ffffff", "#f1f3f1", "#ffffff",
    "#263238", "#71808a", "#9aa8ad",
    "#668f99", "#80aab0", "#4e7882", "#ffffff", "#dce5e3",
)

# Only these three palettes are presented in the simplified theme selector.
# Older saved palettes remain readable for backwards-compatible preferences.
BUILTIN_THEME_KEYS = ("gold", "graphite", "light")
_BUILTIN_THEME_KEYS = frozenset(THEMES)

_current_theme_key = "gold"


def get_current_theme_key():
    """Return the active built-in or user-defined palette key."""
    return _current_theme_key


def set_current_theme_key(theme_key):
    """Select a registered palette, rejecting stale or unknown settings."""
    global _current_theme_key
    if not isinstance(theme_key, str) or theme_key not in THEMES:
        raise ValueError(f"unknown AstraKeys theme: {theme_key!r}")
    _current_theme_key = theme_key
    return _current_theme_key


def _is_valid_theme_color(value):
    """Accept only the hex/rgb/rgba color syntax used by AstraKeys palettes."""
    if not isinstance(value, str):
        return False
    normalized = value.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?", normalized):
        return True
    match = re.fullmatch(
        r"(rgba?)\(\s*([^)]*)\s*\)",
        normalized,
        re.IGNORECASE,
    )
    if match is None:
        return False
    parts = [part.strip() for part in match.group(2).split(",")]
    expected = 4 if match.group(1).lower() == "rgba" else 3
    if len(parts) != expected:
        return False
    try:
        channels = [float(part) for part in parts[:3]]
        if not all(math.isfinite(channel) and 0 <= channel <= 255 for channel in channels):
            return False
        if expected == 4:
            alpha = float(parts[3])
            return math.isfinite(alpha) and 0 <= alpha <= 1
    except (TypeError, ValueError, OverflowError):
        return False
    return True


def register_theme(theme):
    """Validate and register a complete custom palette."""
    if not isinstance(theme, Mapping):
        raise TypeError("theme must be a mapping")
    candidate = dict(theme)
    theme_key = candidate.get("key")
    if (
        not isinstance(theme_key, str)
        or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", theme_key)
    ):
        raise ValueError("theme key must be a lowercase identifier of at most 48 characters")
    if theme_key in _BUILTIN_THEME_KEYS:
        raise ValueError(f"cannot replace built-in AstraKeys theme: {theme_key}")
    missing = _REQUIRED_THEME_FIELDS.difference(candidate)
    if missing:
        names = ", ".join(sorted(missing))
        raise ValueError(f"theme is missing required fields: {names}")
    if not isinstance(candidate.get("name_key"), str) or not candidate["name_key"].strip():
        raise ValueError("theme must define a non-empty name_key")
    if not isinstance(candidate["is_dark"], bool):
        raise TypeError("theme is_dark must be a boolean")
    for field in _THEME_COLOR_FIELDS:
        if not _is_valid_theme_color(candidate[field]):
            raise ValueError(
                f"theme color {field!r} must be a valid hex, rgb or rgba color"
            )
    THEMES[theme_key] = candidate
    return candidate


def get_theme():
    return THEMES.get(_current_theme_key, THEMES["gold"])


def restore_theme_preferences(settings):
    """Restore a saved custom palette before selecting the saved theme key."""
    if not isinstance(settings, Mapping):
        settings = {}

    saved_custom = settings.get("custom_theme")
    if isinstance(saved_custom, Mapping) and saved_custom.get("key") == "custom":
        try:
            register_theme(saved_custom)
        except (TypeError, ValueError):
            # A damaged custom palette must never prevent startup with a built-in.
            pass

    theme_key = settings.get("theme", "gold")
    if not isinstance(theme_key, str) or theme_key not in THEMES:
        theme_key = "gold"
    return set_current_theme_key(theme_key)


_REQUIRED_THEME_FIELDS = frozenset({
    "key", "name_key", "is_dark", "bg", "bg_alt", "panel", "panel_alt",
    "input", "text", "text_muted", "text_dim", "accent", "accent_hover",
    "accent_press", "accent_text", "accent_soft", "border", "border_accent",
    "danger", "danger_hover", "success", "selection", "scrollbar",
    "scrollbar_hover", "overlay_bg", "overlay_text", "overlay_accent",
    "overlay_highlight",
})
_THEME_COLOR_FIELDS = frozenset(_REQUIRED_THEME_FIELDS - {"key", "name_key", "is_dark"})


def _parse_color(value):
    """Parse a Qt/CSS color into RGBA bytes; malformed input becomes opaque white."""
    if not isinstance(value, str):
        return (255, 255, 255, 255)

    normalized = value.strip()
    try:
        if re.fullmatch(r"#[0-9a-fA-F]{3}", normalized):
            red, green, blue = _parse_hex_rgb(normalized)
            return red, green, blue, 255
        if re.fullmatch(r"#[0-9a-fA-F]{6}", normalized):
            red, green, blue = _parse_hex_rgb(normalized)
            return red, green, blue, 255

        match = re.fullmatch(r"(rgba?)\(\s*([^)]*)\s*\)", normalized, re.IGNORECASE)
        if match is None:
            return (255, 255, 255, 255)
        parts = [part.strip() for part in match.group(2).split(",")]
        expected_parts = 4 if match.group(1).lower() == "rgba" else 3
        if len(parts) != expected_parts:
            return (255, 255, 255, 255)

        channels = [float(part) for part in parts[:3]]
        if not all(math.isfinite(channel) for channel in channels):
            return (255, 255, 255, 255)
        rgb = tuple(max(0, min(255, int(channel))) for channel in channels)

        alpha = float(parts[3]) if expected_parts == 4 else 1.0
        if not math.isfinite(alpha):
            return (255, 255, 255, 255)
        alpha_byte = int(max(0.0, min(1.0, alpha)) * 255)
        return (*rgb, alpha_byte)
    except (TypeError, ValueError, OverflowError):
        return (255, 255, 255, 255)



def _rgba_to_str(color):
    values = tuple(color)
    if len(values) != 4:
        raise ValueError("RGBA colors must contain four channels")
    channels = []
    for value in values:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("RGBA channels must be finite")
        channels.append(max(0, min(255, int(number))))
    red, green, blue, alpha = channels
    if alpha >= 255:
        return f"#{red:02x}{green:02x}{blue:02x}"
    return f"rgba({red},{green},{blue},{alpha / 255:.3f})"



def _lerp_rgba(start_color, end_color, progress):
    start = tuple(start_color)
    end = tuple(end_color)
    if len(start) != 4 or len(end) != 4:
        raise ValueError("color interpolation requires two RGBA values")
    amount = float(progress)
    if not math.isfinite(amount):
        raise ValueError("interpolation progress must be finite")
    amount = max(0.0, min(1.0, amount))
    return tuple(start_value + (end_value - start_value) * amount
                 for start_value, end_value in zip(start, end))



def build_qss(t):
    return f"""
    QWidget {{
        background: {t['bg']};
        color: {t['text']};
        font-family: 'Segoe UI Variable', 'Segoe UI', 'Inter', Arial, sans-serif;
        font-size: 9.5pt;
    }}
    QToolTip {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border_accent']};
        padding: 6px 10px;
        border-radius: 7px;
    }}
    QMenu {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border_accent']};
        border-radius: 7px;
        padding: 5px;
    }}
    QMenu::item {{
        padding: 6px 22px;
        border-radius: 5px;
        background: transparent;
    }}
    QMenu::item:selected {{
        background: {t['selection']};
        color: {t['text']};
    }}
    QMenu::separator {{
        height: 1px;
        background: {t['border']};
        margin: 4px 8px;
    }}
    QPushButton {{
        background: {t['panel_alt']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 8px 14px;
        min-height: 22px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background: {t['panel']};
        border-color: {t['border_accent']};
    }}
    QPushButton:pressed {{ background: {t['bg_alt']}; }}
    QPushButton:disabled {{
        color: {t['text_dim']};
        border-color: {t['border']};
        background: {t['bg_alt']};
    }}
    QPushButton[role="nav"] {{
        background: transparent;
        color: {t['text_muted']};
        border: 1px solid transparent;
        border-radius: 9px;
        padding: 8px 14px;
        min-height: 22px;
        font-weight: 600;
    }}
    QPushButton[role="nav"]:hover {{
        background: {t['panel_alt']};
        color: {t['text']};
        border-color: {t['border']};
    }}
    QPushButton[role="nav_active"] {{
        background: {t['accent_soft']};
        color: {t['accent_hover']};
        border: 1px solid {t['border_accent']};
        border-radius: 9px;
        padding: 8px 14px;
        min-height: 22px;
        font-weight: 700;
    }}
    QPushButton[role="nav_active"]:hover {{
        background: {t['selection']};
        border-color: {t['accent']};
    }}
    QPushButton[role="primary"] {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 {t['accent_hover']}, stop:1 {t['accent']});
        color: {t['accent_text']};
        border: 1px solid {t['accent']};
        font-weight: 600;
        padding: 6px 16px;
    }}
    QPushButton[role="primary"]:hover {{
        background: {t['accent_hover']};
        border-color: {t['accent_hover']};
    }}
    QPushButton[role="primary"]:pressed {{ background: {t['accent_press']}; }}
    QPushButton[role="danger"] {{
        background: {t['panel_alt']};
        color: {t['danger']};
        border: 1px solid {t['danger']};
    }}
    QPushButton[role="danger"]:hover {{ background: {t['danger']}; color: #ffffff; }}
    QPushButton[role="icon"], QToolButton[role="icon"] {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 0 7px;
        font-size: 11pt;
    }}
    QPushButton[role="icon"]:hover, QToolButton[role="icon"]:hover {{
        background: {t['accent_soft']};
        border-color: {t['border_accent']};
    }}
    QPushButton[role="icon"]:checked {{
        background: {t['selection']};
        border-color: {t['accent']};
    }}
    QPushButton[recording="true"] {{
        color: {t['danger']};
        background: {t['panel_alt']};
        border: 1px solid {t['danger']};
    }}
    QPushButton[recording="true"]:hover {{
        color: #ffffff;
        background: {t['danger']};
    }}
    QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
        background: {t['input']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 8px 10px;
        selection-background-color: {t['accent']};
        selection-color: {t['accent_text']};
    }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
    QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {t['accent']}; }}
    QComboBox {{
        background: {t['input']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 7px 10px;
        min-height: 24px;
    }}
    QComboBox:hover {{ border-color: {t['border_accent']}; }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border_accent']};
        border-radius: 7px;
        selection-background-color: {t['selection']};
        selection-color: {t['text']};
        outline: none;
        padding: 4px;
    }}
    QCheckBox {{ color: {t['text']}; spacing: 8px; padding: 2px; }}
    QCheckBox::indicator {{
        width: 15px; height: 15px;
        border: 1.5px solid {t['border_accent']};
        border-radius: 4px;
        background: {t['input']};
    }}
    QCheckBox::indicator:hover {{ border-color: {t['accent']}; }}
    QCheckBox::indicator:checked {{
        background: {t['accent']};
        border-color: {t['accent']};
    }}
    QListWidget, QTreeWidget, QTableWidget {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 10px;
        outline: none;
        padding: 4px;
    }}
    QListWidget::item {{ padding: 8px 10px; border-radius: 6px; min-height: 20px; margin: 1px 2px; }}
    QListWidget::item:hover {{ background: {t['panel_alt']}; }}
    QListWidget::item:selected {{ background: {t['selection']}; color: {t['text']}; }}
    QSlider::groove:horizontal {{ height: 5px; background: {t['border']}; border-radius: 3px; }}
    QSlider::handle:horizontal {{
        background: {t['accent']};
        width: 14px; height: 14px;
        margin: -5px 0; border-radius: 7px;
        border: 2px solid {t['panel']};
    }}
    QSlider::handle:horizontal:hover {{ background: {t['accent_hover']}; }}
    QSlider::sub-page:horizontal {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {t['accent']}, stop:1 {t['accent_hover']});
        border-radius: 3px;
    }}
    QProgressBar {{
        background: {t['input']};
        border: 1px solid {t['border']};
        border-radius: 6px;
        height: 8px;
        text-align: center;
        color: transparent;
    }}
    QProgressBar::chunk {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 {t['accent']}, stop:1 {t['accent_hover']});
        border-radius: 4px;
    }}
    QTabWidget::pane {{
        border: 1px solid {t['border']};
        border-radius: 10px;
        top: -1px;
        background: {t['panel']};
    }}
    QTabBar::tab {{
        background: transparent;
        color: {t['text_muted']};
        padding: 9px 18px;
        border: none;
        border-bottom: 2px solid transparent;
        margin-right: 2px;
        font-weight: 500;
    }}
    QTabBar::tab:hover {{ color: {t['text']}; }}
    QTabBar::tab:selected {{ color: {t['accent']}; border-bottom: 2px solid {t['accent']}; }}
    QGroupBox {{
        border: 1px solid {t['border']};
        border-radius: 11px;
        margin-top: 16px;
        padding-top: 12px;
        color: {t['text_muted']};
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 14px;
        padding: 0 6px;
        color: {t['accent']};
    }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {t['scrollbar']}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {t['scrollbar_hover']}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; }}
    QScrollBar::handle:horizontal {{ background: {t['scrollbar']}; border-radius: 5px; min-width: 30px; }}
    QScrollBar::handle:horizontal:hover {{ background: {t['scrollbar_hover']}; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
    QFrame#titlebar {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 {t['bg_alt']}, stop:1 {t['bg']});
        border: none;
        border-bottom: 1px solid {t['border']};
    }}
    QFrame#accent_line {{ background: {t['accent']}; max-height: 2px; min-height: 2px; border: none; }}
    QFrame#main_navigation {{
        background: {t['panel']};
        border: 1px solid {t['border']};
        border-radius: 11px;
    }}
    QFrame#workspace_toolbar {{
        background: {t['panel']};
        border-bottom: 1px solid {t['border']};
    }}
    QPushButton[role="back"] {{
        background: transparent;
        color: {t['text_muted']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 5px 12px;
        font-weight: 600;
    }}
    QPushButton[role="back"]:hover {{
        background: {t['panel_alt']};
        color: {t['text']};
        border-color: {t['border_accent']};
    }}
    QPushButton[role="home_card"] {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 15px;
        text-align: left;
        padding: 0;
        min-width: 270px;
        min-height: 126px;
    }}
    QPushButton[role="home_card"]:hover {{
        background: {t['panel_alt']};
        border: 1px solid {t['accent']};
    }}
    QPushButton[role="home_card"]:pressed {{
        background: {t['selection']};
    }}
    QLabel#home_title {{
        color: {t['accent']};
        font-size: 30pt;
        font-weight: 800;
        background: transparent;
    }}
    QLabel#home_subtitle {{
        color: {t['text_muted']};
        font-size: 10.5pt;
        background: transparent;
        padding-top: 5px;
    }}
    QLabel#home_card_icon {{
        color: {t['accent']};
        font-size: 21pt;
        font-weight: 700;
        background: transparent;
    }}
    QLabel#home_card_title {{
        color: {t['text']};
        font-size: 13pt;
        font-weight: 700;
        background: transparent;
    }}
    QLabel#home_card_arrow {{
        color: {t['accent']};
        font-size: 23pt;
        background: transparent;
    }}
    QLabel#home_card_description {{
        color: {t['text_muted']};
        font-size: 9pt;
        background: transparent;
    }}
    QLabel#workspace_section_title {{
        color: {t['text']};
        font-size: 11pt;
        font-weight: 700;
        background: transparent;
    }}
    QWidget#playlist_panel, QWidget#player_panel {{
        background: {t['panel']};
        border: 1px solid {t['border']};
        border-radius: 12px;
    }}
    QScrollArea#player_scroll_area {{ background: transparent; border: none; }}
    QSplitter::handle:horizontal {{
        background: transparent;
        width: 8px;
        margin: 8px 0;
    }}
    QSplitter::handle:horizontal:hover {{ background: {t['accent_soft']}; border-radius: 4px; }}
    QFrame#statusbar {{
        background: {t['panel']};
        border-top: 1px solid {t['border']};
    }}
    QLabel#app_title {{ font-size: 15pt; font-weight: 750; color: {t['accent']}; background: transparent; }}
    QLabel#section_label {{
        color: {t['text_muted']};
        font-size: 8pt; font-weight: 700;
        letter-spacing: 1.4px;
        background: transparent;
    }}
    QLabel#status_normal {{ color: {t['text_muted']}; font-size: 8pt; background: transparent; }}
    QLabel#status_accent {{ color: {t['accent']}; font-size: 9pt; font-weight: 600; background: transparent; }}
    QLabel#status_pos {{
        color: {t['text_dim']}; font-size: 8pt;
        font-family: 'Consolas', 'Courier New', monospace;
        background: transparent;
    }}
    QLabel#target_status {{
        color: {t['text_muted']};
        background: {t['bg_alt']};
        border: 1px solid {t['border']};
        border-radius: 8px;
        padding: 6px 9px;
        font-size: 8pt;
        font-weight: 650;
    }}
    QLabel#target_status[targetState="ready"] {{
        color: {t['success']};
        border-color: {t['success']};
        background: {t['accent_soft']};
    }}
    QLabel#target_status[targetState="missing"],
    QLabel#target_status[targetState="minimized"],
    QLabel#target_status[targetState="unavailable"] {{
        color: {t['danger']};
        border-color: {t['danger']};
    }}
    QTextEdit#song_display {{
        background: {t['input']};
        border: 1px solid {t['border']};
        border-radius: 10px;
        padding: 12px;
        font-family: 'Consolas', 'Courier New', monospace;
        font-size: 10.5pt;
    }}
    QDialog {{ background: {t['bg']}; }}
    QMessageBox {{ background: {t['panel']}; }}
    QMessageBox QLabel {{ color: {t['text']}; }}
    """


def apply_theme(app):
    if app is None:
        return
    app.setStyleSheet(build_qss(get_theme()))

__all__ = [
    "BUILTIN_THEME_KEYS",
    "THEMES",
    "apply_theme",
    "build_qss",
    "get_current_theme_key",
    "get_theme",
    "register_theme",
    "restore_theme_preferences",
    "set_current_theme_key",
]
