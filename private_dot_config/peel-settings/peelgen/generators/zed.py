"""Zed theme family generated from the shared Peel palette."""

from __future__ import annotations

import json

from ..common import (
    alpha_hex,
    ensure_contrast,
    mix_hex,
    relative_luminance,
)
from .kitty import ansi_palette

ZED_SCHEMA = "https://zed.dev/schema/themes/v0.2.0.json"
ZED_FAMILY = "Peel"
ZED_AUTHOR = "Peel Settings"
THEME_FILE = "peel.json"


def zed_theme_name(settings: dict) -> str:
    background = settings["colors"]["background"]
    return "Peel Dark" if relative_luminance(background) < 0.5 else "Peel Light"


def _syntax_style(
    color: str,
    font_style: str | None = None,
    font_weight: int | None = None,
) -> dict:
    return {
        "color": color,
        "font_style": font_style,
        "font_weight": font_weight,
    }


def zed_theme_data(settings: dict) -> dict:
    """Build the theme-family JSON object for Zed's local themes directory."""
    raw = settings["colors"]
    background = raw["background"]
    foreground = raw["fg"]
    dark = relative_luminance(background) < 0.5
    shade = "#000000" if dark else "#ffffff"

    editor_bg = mix_hex(background, shade, 0.22)
    surface = mix_hex(background, foreground, 0.06)
    raised = mix_hex(background, foreground, 0.13)
    element_bg = mix_hex(background, foreground, 0.07)
    hover = mix_hex(background, foreground, 0.12)
    active = mix_hex(background, foreground, 0.17)
    border = mix_hex(background, foreground, 0.21)
    border_variant = mix_hex(background, foreground, 0.13)
    border_disabled = mix_hex(background, foreground, 0.09)

    text = ensure_contrast(foreground, surface, 7.0)
    editor_text = ensure_contrast(foreground, editor_bg, 7.0)
    muted = ensure_contrast(raw["text_dim"], surface, 4.5)
    placeholder = mix_hex(muted, background, 0.28)
    disabled = mix_hex(muted, background, 0.4)

    accent = ensure_contrast(raw["primary"], surface, 4.5)
    accent_hover = ensure_contrast(mix_hex(accent, text, 0.2), surface, 4.5)
    secondary = ensure_contrast(raw["secondary"], surface, 4.5)
    green = ensure_contrast(raw["green"], surface, 4.5)
    yellow = ensure_contrast(raw["yellow"], surface, 4.5)
    orange = ensure_contrast(raw["orange"], surface, 4.5)
    red = ensure_contrast(raw["red"], surface, 4.5)
    error = ensure_contrast(raw["error"], surface, 4.5)
    warning = ensure_contrast(raw["warning"], surface, 4.5)
    info = ensure_contrast(raw["info"], surface, 4.5)
    blue = ensure_contrast(raw["blue"], surface, 4.5)

    primary = accent
    selected = mix_hex(background, accent, 0.26)
    comment = muted
    comment_doc = ensure_contrast(mix_hex(muted, text, 0.25), editor_bg, 4.5)
    hint = ensure_contrast(mix_hex(info, muted, 0.45), surface, 4.5)
    predictive = ensure_contrast(mix_hex(blue, muted, 0.5), surface, 4.5)

    ansi = ansi_palette(settings)
    terminal_bg = editor_bg

    def ansi_dim(color: str) -> str:
        return mix_hex(color, terminal_bg, 0.34)

    def semantic(
        name: str, color: str, *, border_mix: float = 0.38
    ) -> dict[str, str]:
        return {
            name: color,
            f"{name}.background": alpha_hex(color, 0.14),
            f"{name}.border": mix_hex(background, color, border_mix),
        }

    accents = [
        accent,
        secondary,
        info,
        green,
        yellow,
        orange,
        red,
        blue,
    ]
    players = [
        {
            "cursor": color,
            "background": color,
            "selection": alpha_hex(color, 0.24),
        }
        for color in accents
    ]

    syntax = {
        "attribute": _syntax_style(primary),
        "boolean": _syntax_style(orange),
        "comment": _syntax_style(comment, "italic"),
        "comment.doc": _syntax_style(comment_doc, "italic"),
        "constant": _syntax_style(orange),
        "constructor": _syntax_style(info),
        "embedded": _syntax_style(editor_text),
        "emphasis": _syntax_style(accent, "italic"),
        "emphasis.strong": _syntax_style(accent, font_weight=700),
        "enum": _syntax_style(yellow),
        "function": _syntax_style(primary),
        "hint": _syntax_style(hint),
        "keyword": _syntax_style(blue),
        "label": _syntax_style(primary),
        "link_text": _syntax_style(primary, "italic"),
        "link_uri": _syntax_style(info),
        "namespace": _syntax_style(editor_text),
        "number": _syntax_style(orange),
        "operator": _syntax_style(info),
        "predictive": _syntax_style(predictive, "italic"),
        "preproc": _syntax_style(blue),
        "primary": _syntax_style(editor_text),
        "property": _syntax_style(red),
        "punctuation": _syntax_style(editor_text),
        "punctuation.bracket": _syntax_style(secondary),
        "punctuation.delimiter": _syntax_style(muted),
        "punctuation.list_marker": _syntax_style(red),
        "punctuation.markup": _syntax_style(orange),
        "punctuation.special": _syntax_style(secondary),
        "selector": _syntax_style(orange),
        "selector.pseudo": _syntax_style(primary),
        "string": _syntax_style(green),
        "string.escape": _syntax_style(warning),
        "string.regex": _syntax_style(yellow),
        "string.special": _syntax_style(info),
        "string.special.symbol": _syntax_style(orange),
        "tag": _syntax_style(primary),
        "text.literal": _syntax_style(green),
        "title": _syntax_style(primary, font_weight=700),
        "type": _syntax_style(yellow),
        "variable": _syntax_style(editor_text),
        "variable.parameter": _syntax_style(red),
        "variable.special": _syntax_style(orange),
        "variant": _syntax_style(primary),
        "diff.plus": _syntax_style(green),
        "diff.minus": _syntax_style(red),
    }

    style: dict = {
        "accents": accents,
        "background": background,
        "background.appearance": "opaque",
        "border": border,
        "border.variant": border_variant,
        "border.focused": accent,
        "border.selected": mix_hex(background, accent, 0.35),
        "border.transparent": "#00000000",
        "border.disabled": border_disabled,
        "elevated_surface.background": raised,
        "surface.background": surface,
        "element.background": element_bg,
        "element.hover": hover,
        "element.active": active,
        "element.selected": selected,
        "element.disabled": mix_hex(element_bg, background, 0.35),
        "drop_target.background": alpha_hex(accent, 0.32),
        "ghost_element.background": "#00000000",
        "ghost_element.hover": alpha_hex(text, 0.10),
        "ghost_element.active": alpha_hex(text, 0.16),
        "ghost_element.selected": alpha_hex(accent, 0.24),
        "ghost_element.disabled": alpha_hex(text, 0.03),
        "text": text,
        "text.muted": muted,
        "text.placeholder": placeholder,
        "text.disabled": disabled,
        "text.accent": accent,
        "icon": text,
        "icon.muted": muted,
        "icon.disabled": disabled,
        "icon.placeholder": placeholder,
        "icon.accent": accent,
        "status_bar.background": background,
        "title_bar.background": background,
        "title_bar.inactive_background": mix_hex(background, shade, 0.16),
        "toolbar.background": editor_bg,
        "tab_bar.background": surface,
        "tab.inactive_background": surface,
        "tab.active_background": editor_bg,
        "search.match_background": alpha_hex(accent, 0.38),
        "search.active_match_background": alpha_hex(warning, 0.46),
        "panel.background": surface,
        "panel.focused_border": accent,
        "panel.indent_guide": alpha_hex(border, 0.45),
        "panel.indent_guide_active": alpha_hex(border, 0.85),
        "panel.indent_guide_hover": alpha_hex(border, 0.65),
        "pane.focused_border": accent,
        "pane_group.border": border_variant,
        "scrollbar.thumb.background": alpha_hex(mix_hex(text, background, 0.5), 0.45),
        "scrollbar.thumb.hover_background": alpha_hex(text, 0.65),
        "scrollbar.thumb.border": border_variant,
        "scrollbar.track.background": "#00000000",
        "scrollbar.track.border": alpha_hex(border, 0.35),
        "editor.foreground": editor_text,
        "editor.background": editor_bg,
        "editor.gutter.background": editor_bg,
        "editor.subheader.background": surface,
        "editor.indent_guide": alpha_hex(border, 0.42),
        "editor.indent_guide_active": alpha_hex(border, 0.82),
        "editor.active_line.background": alpha_hex(hover, 0.85),
        "editor.highlighted_line.background": alpha_hex(hover, 0.55),
        "editor.line_number": muted,
        "editor.active_line_number": accent,
        "editor.hover_line_number": text,
        "editor.invisible": alpha_hex(muted, 0.65),
        "editor.wrap_guide": alpha_hex(border, 0.18),
        "editor.active_wrap_guide": alpha_hex(border, 0.4),
        "editor.document_highlight.bracket_background": alpha_hex(accent, 0.22),
        "editor.document_highlight.read_background": alpha_hex(accent, 0.16),
        "editor.document_highlight.write_background": alpha_hex(secondary, 0.2),
        "terminal.background": terminal_bg,
        "terminal.foreground": editor_text,
        "terminal.bright_foreground": ansi["bright_white"],
        "terminal.dim_foreground": ansi["bright_black"],
        "terminal.ansi.background": terminal_bg,
        "terminal.ansi.black": ansi["black"],
        "terminal.ansi.bright_black": ansi["bright_black"],
        "terminal.ansi.dim_black": ansi_dim(ansi["black"]),
        "terminal.ansi.red": ansi["red"],
        "terminal.ansi.bright_red": ansi["bright_red"],
        "terminal.ansi.dim_red": ansi_dim(ansi["red"]),
        "terminal.ansi.green": ansi["green"],
        "terminal.ansi.bright_green": ansi["bright_green"],
        "terminal.ansi.dim_green": ansi_dim(ansi["green"]),
        "terminal.ansi.yellow": ansi["yellow"],
        "terminal.ansi.bright_yellow": ansi["bright_yellow"],
        "terminal.ansi.dim_yellow": ansi_dim(ansi["yellow"]),
        "terminal.ansi.blue": ansi["blue"],
        "terminal.ansi.bright_blue": ansi["bright_blue"],
        "terminal.ansi.dim_blue": ansi_dim(ansi["blue"]),
        "terminal.ansi.magenta": ansi["magenta"],
        "terminal.ansi.bright_magenta": ansi["bright_magenta"],
        "terminal.ansi.dim_magenta": ansi_dim(ansi["magenta"]),
        "terminal.ansi.cyan": ansi["cyan"],
        "terminal.ansi.bright_cyan": ansi["bright_cyan"],
        "terminal.ansi.dim_cyan": ansi_dim(ansi["cyan"]),
        "terminal.ansi.white": ansi["white"],
        "terminal.ansi.bright_white": ansi["bright_white"],
        "terminal.ansi.dim_white": mix_hex(ansi["white"], terminal_bg, 0.38),
        "link_text.hover": accent_hover,
        "version_control.added": green,
        "version_control.modified": warning,
        "version_control.deleted": red,
        "version_control.word_added": alpha_hex(green, 0.35),
        "version_control.word_deleted": alpha_hex(red, 0.46),
        "version_control.conflict_marker.ours": alpha_hex(green, 0.12),
        "version_control.conflict_marker.theirs": alpha_hex(accent, 0.12),
        "players": players,
        "syntax": syntax,
    }
    style.update(semantic("conflict", orange))
    style.update(semantic("created", green))
    style.update(semantic("deleted", red))
    style.update(semantic("error", error))
    style.update(semantic("hidden", muted))
    style.update(semantic("hint", hint))
    style.update(semantic("ignored", muted))
    style.update(semantic("info", info))
    style.update(semantic("modified", warning))
    style.update(semantic("predictive", predictive))
    style.update(semantic("renamed", info))
    style.update(semantic("success", green))
    style.update(semantic("unreachable", muted))
    style.update(semantic("warning", warning))

    theme_name = zed_theme_name(settings)
    return {
        "$schema": ZED_SCHEMA,
        "name": ZED_FAMILY,
        "author": ZED_AUTHOR,
        "themes": [
            {
                "name": theme_name,
                "appearance": "dark" if dark else "light",
                "style": style,
            }
        ],
    }


def zed_theme(settings: dict) -> str:
    """Render the Zed local theme file as formatted JSON."""
    return json.dumps(zed_theme_data(settings), indent=2) + "\n"


def is_peel_zed_theme(text: str) -> bool:
    """Whether ``text`` is a Peel-generated Zed theme family."""
    try:
        data = json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    return data.get("name") == ZED_FAMILY and data.get("author") == ZED_AUTHOR


def zed_theme_errors(text: str) -> list[str]:
    """Return structural validation errors for a Zed theme-family file."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [f"Zed: {exc}"]
    if not isinstance(data, dict):
        return ["Zed: theme file must contain a JSON object"]

    errors: list[str] = []
    family_name = data.get("name")
    if not isinstance(family_name, str) or not family_name.strip():
        errors.append("Zed: theme family is missing a name")
    author = data.get("author")
    if not isinstance(author, str) or not author.strip():
        errors.append("Zed: theme family is missing an author")
    themes = data.get("themes")
    if not isinstance(themes, list) or not themes:
        errors.append("Zed: theme family has no themes")
        return errors

    for index, theme in enumerate(themes):
        label = f"Zed: theme {index + 1}"
        if not isinstance(theme, dict):
            errors.append(f"{label} is not a JSON object")
            continue
        theme_name = theme.get("name")
        if not isinstance(theme_name, str) or not theme_name.strip():
            errors.append(f"{label} is missing a name")
        else:
            label = f"Zed: theme {theme_name!r}"
        if theme.get("appearance") not in ("light", "dark"):
            errors.append(f"{label} appearance must be 'light' or 'dark'")
        style = theme.get("style")
        if not isinstance(style, dict):
            errors.append(f"{label} is missing style")
            continue
        for key in ("background", "editor.background", "text", "syntax"):
            if key not in style:
                errors.append(f"{label} is missing style.{key}")
        syntax = style.get("syntax")
        if not isinstance(syntax, dict) or not syntax:
            errors.append(f"{label} has no syntax highlight styles")
    return errors
