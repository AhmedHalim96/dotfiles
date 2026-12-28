"""Stylesheet sections for GTK bar popups and the control center."""

from __future__ import annotations

from ....common import rgba_css
from ....schema import FONT_SIZES, RADII
from .base import base_style
from .cc_bar import cc_bar_style
from .cc_controls import cc_controls_style
from .cc_detail import cc_detail_style
from .cc_home import cc_home_style
from .cc_mpris import cc_mpris_style
from .cc_pages import cc_pages_style
from .notifications import notifications_style


def popup_style(settings: dict, radius: int, card_radius: int) -> list[str]:
    """Stylesheet lines for bar popups, layout chooser and control center."""
    del radius
    colors = settings["colors"]
    appearance = settings["appearance"]
    font_scale = appearance["font_scale"]
    tokens = {
        "fg": colors["fg"],
        "dim": colors["text_dim"],
        "primary": colors["primary"],
        "secondary": colors["secondary"],
        "background": colors["background"],
        "error": colors["error"],
        "warning": colors["warning"],
        "green": colors["green"],
        "yellow": colors["yellow"],
        "blue": colors["blue"],
        "bt_blue": colors["bt_blue"],
        "panel_bg": rgba_css(colors["background"], 0.97),
        "panel_border": rgba_css(colors["primary"], 0.28),
        "surface": rgba_css(colors["fg"], 0.045),
        "surface_soft": rgba_css(colors["fg"], 0.06),
        "surface_hover": rgba_css(colors["fg"], 0.10),
        "border_soft": rgba_css(colors["fg"], 0.08),
        "panel_radius": max(
            0, round(RADII["panel"] * appearance["radius_scale"])
        ),
        "tile_radius": max(
            0, round(RADII["xl"] * appearance["radius_scale"])
        ),
        "card_radius": card_radius,
        "font_xs": max(8, round(FONT_SIZES["xs"] * font_scale)),
        "font_sm": round(FONT_SIZES["sm"] * font_scale),
        "font_md": round(FONT_SIZES["md"] * font_scale),
        "font_lg": round(FONT_SIZES["lg"] * font_scale),
        "font_title": round(FONT_SIZES["title"] * font_scale),
        "font_xl": round(FONT_SIZES["xl"] * font_scale),
        "font_hero": round(FONT_SIZES["hero"] * font_scale),
        "font_2xl": round(FONT_SIZES["2xl"] * font_scale),
        "font_display": round(FONT_SIZES["display"] * font_scale),
    }
    lines: list[str] = []
    lines.extend(base_style(tokens))
    lines.extend(cc_bar_style(tokens))
    lines.extend(cc_home_style(tokens))
    lines.extend(cc_detail_style(tokens))
    lines.extend(cc_controls_style(tokens))
    lines.extend(cc_pages_style(tokens))
    lines.extend(cc_mpris_style(tokens))
    lines.extend(notifications_style(tokens))
    return lines


__all__ = ["popup_style"]
