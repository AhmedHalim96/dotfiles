"""CopyQ theme INI (loaded with loadTheme or written to copyq.conf)."""

from __future__ import annotations

import ast
from pathlib import Path

from ..common import mix_hex, readable_on
from ..schema import TargetDirs


def copyq_theme_values(path: Path) -> dict[str, str]:
    """Read theme values from an INI file written by CopyQ or Peel."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    values: dict[str, str] = {}
    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if section not in ("General", "Theme") or not line:
            continue
        if line.startswith((";", "#")) or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            try:
                value = ast.literal_eval(value)
            except (SyntaxError, ValueError):
                value = value[1:-1]
        values[key] = value
    return values


def _copyq_current_theme(path: Path) -> dict[str, str]:
    """Read CopyQ's current [Theme] values, used to preserve fonts and toggles."""
    return copyq_theme_values(path)


def copyq_ini_value(value: str) -> str:
    value = str(value)
    if not value:
        return ""
    if any(char in value for char in ' \t;"$'):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def copyq_theme(settings: dict, dirs: TargetDirs) -> str:
    colors = settings["colors"]
    copyq = settings["apps"]["copyq"]
    background = colors["background"]
    foreground = colors["fg"]
    accent = colors[copyq["accent"]]
    surface = mix_hex(background, foreground, 0.06)
    field = mix_hex(background, foreground, 0.1)
    hover = mix_hex(background, foreground, 0.14)
    active = mix_hex(background, accent, 0.35)
    border = mix_hex(background, foreground, 0.18)
    dim = colors["text_dim"]
    on_accent = readable_on(accent, background, "#fefefe")

    current = _copyq_current_theme(dirs.copyq / "copyq.conf")

    def keep(key: str, fallback: str = "") -> str:
        value = current.get(key, "").strip()
        return value or fallback

    def flag(key: str, fallback: str) -> str:
        value = current.get(key, "").strip().lower()
        return value if value in ("true", "false") else fallback

    values: dict[str, str] = {
        "bg": background,
        "fg": foreground,
        "alt_bg": surface,
        "edit_bg": field,
        "edit_fg": foreground,
        "num_fg": dim,
        "num_sel_fg": accent,
        "sel_bg": accent,
        "sel_fg": on_accent,
        "find_bg": accent,
        "find_fg": on_accent,
        "notes_bg": surface,
        "notes_fg": foreground,
        "notification_bg": accent,
        "notification_fg": on_accent,
        # Extra variables referenced by the CSS below.
        "hover_bg": hover,
        "active_bg": active,
        "border": border,
        "dim_fg": dim,
        # Stylesheets and layout toggles.
        "css": "",
        "css_template_items": "items",
        "css_template_main_window": "main_window",
        "css_template_menu": "menu",
        "css_template_notification": "notification",
        "css_template_tooltip": "tooltip",
        "item_css": "padding: 0.2em;",
        "alt_item_css": "background: ${alt_bg};",
        "hover_item_css": "background: ${hover_bg};",
        "cur_item_css": "border: 1px solid ${sel_bg}; border-radius: 6px;",
        "item_spacing": "",
        "notes_css": "background: ${notes_bg}; color: ${notes_fg};",
        "menu_css": (
            "border: 1px solid ${border}; background: ${alt_bg}; "
            "color: ${fg}; border-radius: 8px;"
        ),
        "menu_bar_css": "background: ${bg}; color: ${fg};",
        "menu_bar_selected_css": "background: ${sel_bg}; color: ${sel_fg};",
        "menu_bar_disabled_css": "color: ${dim_fg};",
        "tab_bar_css": "background: ${bg};",
        "tab_bar_tab_selected_css": (
            "padding: 0.45em 0.7em; background: ${alt_bg}; color: ${sel_bg}; "
            "border-bottom: 2px solid ${sel_bg}; border-radius: 6px 6px 0 0;"
        ),
        "tab_bar_tab_unselected_css": (
            "padding: 0.45em 0.7em; background: ${bg}; color: ${dim_fg}; "
            "border-radius: 6px 6px 0 0;"
        ),
        "tab_bar_scroll_buttons_css": "background: ${bg}; color: ${fg}; border: 0;",
        "tab_bar_item_counter": "color: ${dim_fg}; font-size: 6pt;",
        "tab_bar_sel_item_counter": "color: ${sel_bg};",
        "tab_tree_css": "color: ${fg}; background-color: ${bg};",
        "tab_tree_sel_item_css": (
            "color: ${sel_fg}; background-color: ${sel_bg}; border-radius: 6px;"
        ),
        "tab_tree_item_counter": "color: ${dim_fg}; font-size: 6pt;",
        "tab_tree_sel_item_counter": "color: ${sel_fg};",
        "tool_bar_css": "color: ${fg}; background-color: ${bg}; border: 0;",
        "tool_button_css": (
            "color: ${fg}; background: transparent; border: 0; border-radius: 6px;"
        ),
        "tool_button_selected_css": (
            "background: ${active_bg}; color: ${fg}; border: 1px solid ${border};"
        ),
        "tool_button_pressed_css": "background: ${sel_bg}; color: ${sel_fg};",
        "search_bar": (
            "background: ${edit_bg}; color: ${edit_fg}; border: 1px solid ${border}; "
            "border-radius: 6px; margin: 2px;"
        ),
        "search_bar_focused": "border: 1px solid ${sel_bg};",
        "show_number": flag("show_number", "true"),
        "show_scrollbars": flag("show_scrollbars", "true"),
        "style_main_window": "true",
        "use_system_icons": flag("use_system_icons", "true"),
        "font_antialiasing": flag("font_antialiasing", "true"),
        "icon_size": keep("icon_size", "16"),
        "num_margin": keep("num_margin", "2"),
    }

    for key in ("font", "edit_font", "find_font", "num_font", "notes_font", "notification_font"):
        value = keep(key)
        if value:
            values[key] = value

    lines = ["[General]"]
    for key in sorted(values):
        lines.append(f"{key}={copyq_ini_value(values[key])}")
    return "\n".join(lines) + "\n"
