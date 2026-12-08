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
    # Original AstraKeys identity: true black with classic gold.
    "original": _mk_theme("original", "theme.original", True,
        "#000000", "#080808", "#101010", "#181611", "#090909",
        "#f5f1e8", "#b8ae95", "#756c57",
        "#d4af37", "#f0cc5c", "#a9841e", "#0a0802", "#282314",
        danger="#d96b6b", danger_hover="#ea8585", success="#79b8a2"),
    # Graphite with warm wood / camel accents.
    "graphite": _mk_theme("graphite", "theme.graphite", True,
        "#17191c", "#1e2125", "#25292d", "#2d3236", "#1d2226",
        "#f3eee7", "#b8ada1", "#82766a",
        "#c49a6c", "#d6b08a", "#a77d53", "#20170f", "#3a3c3d",
        danger="#d97872", danger_hover="#e58b84", success="#82b6a1"),
    # Warm milk / ivory surfaces with a restrained mint accent.
    "light": _mk_theme("light", "theme.light", False,
        "#f5f2ea", "#eeeae0", "#fffdf7", "#f2f1e9", "#fffefa",
        "#29383a", "#657678", "#899694",
        "#4f8d7e", "#68a595", "#3b7468", "#ffffff", "#d8e0db",
        danger="#c65f60", danger_hover="#d87575", success="#4f927e"),
}

_BUILTIN_THEME_KEYS = frozenset(THEMES)

_current_theme_key = "original"

# Migrate saved values from releases that exposed experimental palettes.
_LEGACY_THEME_ALIASES = {
    "gold": "original",
    "mono": "original",
    "sand": "light",
    "blue": "graphite",
    "purple": "graphite",
    "green": "graphite",
    "pink": "graphite",
    "red": "graphite",
    "cyan": "graphite",
    "orange": "graphite",
    "custom": "graphite",
}


def get_current_theme_key():
    """Return the active built-in or user-defined palette key."""
    return _current_theme_key


def set_current_theme_key(theme_key):
    """Select a registered palette, rejecting stale or unknown settings."""
    global _current_theme_key
    if not isinstance(theme_key, str):
        raise TypeError("theme key must be a string")
    theme_key = _LEGACY_THEME_ALIASES.get(theme_key, theme_key)
    if theme_key not in THEMES:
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
    return THEMES.get(_current_theme_key, THEMES["original"])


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
    """Build the shared desktop design system from the active color tokens."""
    return f"""
    QWidget {{
        background: {t['bg']};
        color: {t['text']};
        font-family: 'Segoe UI Variable', 'Segoe UI', 'Inter', Arial, sans-serif;
        font-size: 9.5pt;
        outline: none;
    }}
    QMainWindow {{ background: {t['bg']}; }}
    QToolTip {{
        background: {t['panel_alt']};
        color: {t['text']};
        border: 1px solid {t['border_accent']};
        border-radius: 8px;
        padding: 7px 10px;
        font-size: 9pt;
    }}
    QMenu {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 10px;
        padding: 6px;
    }}
    QMenu::item {{
        padding: 8px 26px 8px 12px;
        border-radius: 7px;
        background: transparent;
    }}
    QMenu::item:selected {{
        background: {t['selection']};
        color: {t['text']};
    }}
    QMenu::separator {{
        height: 1px;
        background: {t['border']};
        margin: 6px 8px;
    }}

    QPushButton {{
        background: {t['panel_alt']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 9px;
        padding: 8px 14px;
        min-height: 24px;
        font-weight: 550;
    }}
    QPushButton:hover {{
        background: {t['panel']};
        border-color: {t['border_accent']};
    }}
    QPushButton:pressed {{
        background: {t['bg_alt']};
        border-color: {t['accent']};
    }}
    QPushButton:disabled {{
        color: {t['text_dim']};
        border-color: {t['border']};
        background: {t['bg_alt']};
    }}
    QPushButton[role="primary"] {{
        background: {t['accent']};
        color: {t['accent_text']};
        border: 1px solid {t['accent']};
        border-radius: 10px;
        font-weight: 700;
        padding: 9px 18px;
    }}
    QPushButton[role="primary"]:hover {{
        background: {t['accent_hover']};
        border-color: {t['accent_hover']};
    }}
    QPushButton[role="primary"]:pressed {{
        background: {t['accent_press']};
        border-color: {t['accent_press']};
    }}
    QPushButton[role="navigation"] {{
        background: transparent;
        color: {t['text_muted']};
        border: 1px solid transparent;
        border-radius: 9px;
        padding: 8px 14px;
        min-height: 20px;
        font-weight: 650;
    }}
    QPushButton[role="navigation"]:hover {{
        background: {t['panel_alt']};
        color: {t['text']};
        border-color: {t['border']};
    }}
    QPushButton[role="navigation"]:checked {{
        background: {t['accent_soft']};
        color: {t['accent']};
        border-color: {t['border_accent']};
    }}
    QPushButton[role="secondary"] {{
        background: {t['panel_alt']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 9px;
        padding: 8px 13px;
        font-weight: 600;
    }}
    QPushButton[role="secondary"]:hover {{
        background: {t['panel']};
        border-color: {t['border_accent']};
    }}
    QPushButton[role="secondary"]:checked {{
        background: {t['selection']};
        color: {t['accent']};
        border-color: {t['border_accent']};
    }}
    QPushButton[role="danger"] {{
        background: {t['panel_alt']};
        color: {t['danger']};
        border: 1px solid {t['danger']};
    }}
    QPushButton[role="danger"]:hover {{
        background: {t['danger']};
        color: #ffffff;
    }}
    QPushButton[role="icon"] {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 9px;
        padding: 0 9px;
        font-size: 11pt;
    }}
    QPushButton[role="icon"]:hover {{
        background: {t['accent_soft']};
        border-color: {t['border_accent']};
    }}
    QPushButton[role="icon"]:checked {{
        background: {t['selection']};
        border-color: {t['accent']};
        color: {t['accent']};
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
        border-radius: 9px;
        padding: 9px 11px;
        selection-background-color: {t['accent']};
        selection-color: {t['accent_text']};
    }}
    QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover,
    QSpinBox:hover, QDoubleSpinBox:hover {{
        border-color: {t['border_accent']};
    }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
    QSpinBox:focus, QDoubleSpinBox:focus {{
        border: 1px solid {t['accent']};
        background: {t['input']};
    }}
    QComboBox {{
        background: {t['input']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 9px;
        padding: 7px 11px;
        min-height: 25px;
    }}
    QComboBox:hover {{ border-color: {t['border_accent']}; }}
    QComboBox:focus {{ border-color: {t['accent']}; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox QAbstractItemView {{
        background: {t['panel']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 9px;
        selection-background-color: {t['selection']};
        selection-color: {t['text']};
        outline: none;
        padding: 5px;
    }}
    QCheckBox {{ color: {t['text']}; spacing: 9px; padding: 3px; }}
    QCheckBox::indicator {{
        width: 17px;
        height: 17px;
        border: 1px solid {t['border_accent']};
        border-radius: 5px;
        background: {t['input']};
    }}
    QCheckBox::indicator:hover {{ border-color: {t['accent']}; }}
    QCheckBox::indicator:checked {{
        background: {t['accent']};
        border-color: {t['accent']};
    }}

    QListWidget, QTreeWidget, QTableWidget {{
        background: {t['panel']};
        alternate-background-color: {t['panel_alt']};
        color: {t['text']};
        border: 1px solid {t['border']};
        border-radius: 11px;
        outline: none;
        padding: 6px;
        gridline-color: {t['border']};
    }}
    QListWidget::item {{
        padding: 9px 11px;
        border-radius: 7px;
        min-height: 20px;
        border: 1px solid transparent;
    }}
    QListWidget::item:hover {{ background: {t['panel_alt']}; }}
    QListWidget::item:selected {{
        background: {t['selection']};
        color: {t['text']};
        border-color: {t['border_accent']};
    }}

    QSlider::groove:horizontal {{
        height: 6px;
        background: {t['border']};
        border-radius: 3px;
    }}
    QSlider::handle:horizontal {{
        background: {t['accent']};
        width: 16px;
        height: 16px;
        margin: -5px 0;
        border-radius: 8px;
        border: 2px solid {t['panel']};
    }}
    QSlider::handle:horizontal:hover {{ background: {t['accent_hover']}; }}
    QSlider::sub-page:horizontal {{
        background: {t['accent']};
        border-radius: 3px;
    }}
    QProgressBar {{
        background: {t['input']};
        border: 1px solid {t['border']};
        border-radius: 6px;
        height: 10px;
        text-align: center;
        color: transparent;
    }}
    QProgressBar::chunk {{
        background: {t['accent']};
        border-radius: 5px;
    }}

    QTabWidget::pane {{
        border: 1px solid {t['border']};
        border-radius: 11px;
        top: -1px;
        background: {t['panel']};
    }}
    QTabBar::tab {{
        background: {t['bg_alt']};
        color: {t['text_muted']};
        padding: 9px 15px;
        border: 1px solid transparent;
        border-radius: 8px;
        margin: 3px 4px 5px 0;
        font-weight: 600;
    }}
    QTabBar::tab:hover {{
        color: {t['text']};
        background: {t['panel_alt']};
    }}
    QTabBar::tab:selected {{
        color: {t['accent']};
        background: {t['selection']};
        border-color: {t['border_accent']};
    }}

    QGroupBox {{
        border: 1px solid {t['border']};
        border-radius: 11px;
        margin-top: 16px;
        padding: 15px 12px 10px 12px;
        color: {t['text_muted']};
        font-weight: 650;
        background: {t['panel']};
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 14px;
        padding: 0 7px;
        color: {t['accent']};
        background: {t['bg']};
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {t['scrollbar']};
        border-radius: 5px;
        min-height: 32px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {t['scrollbar_hover']}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 10px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {t['scrollbar']};
        border-radius: 5px;
        min-width: 32px;
    }}
    QScrollBar::handle:horizontal:hover {{ background: {t['scrollbar_hover']}; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

    QFrame#titlebar {{
        background: {t['bg_alt']};
        border: none;
        border-bottom: 1px solid {t['border']};
    }}
    QFrame#navigation_bar {{
        background: {t['panel']};
        border-bottom: 1px solid {t['border']};
    }}
    QWidget#surface_panel, QScrollArea#surface_panel {{
        background: {t['panel']};
        border: 1px solid {t['border']};
        border-radius: 13px;
    }}
    QWidget#player_content {{
        background: transparent;
        border: none;
    }}
    QFrame#transport_panel {{
        background: {t['panel_alt']};
        border: 1px solid {t['border']};
        border-radius: 12px;
    }}
    QTabWidget#playlist_tabs::pane {{
        background: transparent;
        border: none;
        top: -1px;
    }}
    QTabWidget#playlist_tabs QTabBar::tab {{
        background: transparent;
        border: 1px solid transparent;
        padding: 8px 13px;
        margin: 2px 3px 4px 0;
    }}
    QTabWidget#playlist_tabs QTabBar::tab:selected {{
        background: {t['selection']};
        color: {t['accent']};
        border-color: {t['border_accent']};
    }}
    QListWidget#song_list {{
        background: {t['bg_alt']};
        border: 1px solid {t['border']};
        border-radius: 10px;
        padding: 5px;
    }}
    QLineEdit#playlist_search {{
        min-height: 28px;
        padding: 8px 12px;
    }}
    QProgressBar#playback_progress {{
        background: {t['border']};
        border: none;
        border-radius: 3px;
        height: 7px;
        max-height: 7px;
    }}
    QProgressBar#playback_progress::chunk {{
        background: {t['accent']};
        border-radius: 3px;
    }}
    QLabel#current_song_title {{
        color: {t['text']};
        font-size: 10pt;
        font-weight: 650;
        background: transparent;
    }}
    QFrame#statusbar {{
        background: {t['bg_alt']};
        border-top: 1px solid {t['border']};
    }}
    QFrame#trainer_card {{
        background: {t['panel']};
        border: 1px solid {t['border']};
        border-radius: 12px;
    }}
    QFrame#trainer_target {{
        background: {t['panel_alt']};
        border: 1px solid {t['border_accent']};
        border-radius: 14px;
    }}
    QLabel#trainer_target_note {{
        color: {t['accent']};
        font-size: 30pt;
        font-weight: 750;
        background: transparent;
    }}
    QLabel#status_success {{
        color: {t['success']};
        font-weight: 650;
        background: transparent;
    }}
    QLabel#status_error {{
        color: {t['danger']};
        font-weight: 650;
        background: transparent;
    }}
    QSplitter::handle:horizontal {{
        width: 8px;
        background: transparent;
    }}
    QSplitter::handle:horizontal:hover {{
        background: {t['border_accent']};
        border-radius: 4px;
    }}
    QSplitter::handle:vertical {{
        height: 8px;
        background: transparent;
    }}
    QFrame#accent_line {{
        background: {t['accent']};
        max-height: 2px;
        min-height: 2px;
        border: none;
    }}
    QLabel#app_title {{
        font-size: 16pt;
        font-weight: 750;
        color: {t['text']};
        background: transparent;
    }}
    QLabel#section_label {{
        color: {t['text_muted']};
        font-size: 8pt;
        font-weight: 750;
        letter-spacing: 1.4px;
        background: transparent;
        padding: 2px 0;
    }}
    QLabel#status_normal {{
        color: {t['text_muted']};
        font-size: 8.5pt;
        background: transparent;
    }}
    QLabel#status_accent {{
        color: {t['accent']};
        font-size: 9pt;
        font-weight: 700;
        background: transparent;
    }}
    QLabel[role="success"] {{
        color: {t['success']};
        font-size: 9pt;
        font-weight: 650;
        background: transparent;
    }}
    QLabel#status_pos {{
        color: {t['text_dim']};
        font-size: 8pt;
        font-family: 'Cascadia Code', 'Consolas', monospace;
        background: transparent;
    }}
    QTextEdit#song_display {{
        background: {t['input']};
        border: 1px solid {t['border']};
        border-radius: 11px;
        padding: 12px;
        font-family: 'Cascadia Code', 'Consolas', monospace;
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
    "THEMES",
    "apply_theme",
    "build_qss",
    "get_current_theme_key",
    "get_theme",
    "register_theme",
    "set_current_theme_key",
]
