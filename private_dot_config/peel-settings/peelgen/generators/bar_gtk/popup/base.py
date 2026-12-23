"""Popup surfaces, calendar and layout chooser styles."""

from __future__ import annotations

from ....common import rgba_css


def base_style(tokens: dict) -> list[str]:
    fg = tokens["fg"]
    dim = tokens["dim"]
    primary = tokens["primary"]
    secondary = tokens["secondary"]
    background = tokens["background"]
    error = tokens["error"]
    warning = tokens["warning"]
    green = tokens["green"]
    yellow = tokens["yellow"]
    blue = tokens["blue"]
    bt_blue = tokens["bt_blue"]
    panel_bg = tokens["panel_bg"]
    panel_border = tokens["panel_border"]
    surface = tokens["surface"]
    surface_soft = tokens["surface_soft"]
    surface_hover = tokens["surface_hover"]
    border_soft = tokens["border_soft"]
    panel_radius = tokens["panel_radius"]
    tile_radius = tokens["tile_radius"]
    card_radius = tokens["card_radius"]
    font_xs = tokens["font_xs"]
    font_sm = tokens["font_sm"]
    font_md = tokens["font_md"]
    font_lg = tokens["font_lg"]
    font_title = tokens["font_title"]
    font_xl = tokens["font_xl"]
    font_hero = tokens["font_hero"]
    font_2xl = tokens["font_2xl"]
    font_display = tokens["font_display"]
    return [
        "/* Popup surfaces and control center. */",
        "window.peel-popup-window,",
        "window.peel-popup-closer {",
        "  background-color: transparent;",
        "  background-image: none;",
        "}",
        ".peel-popup-panel {",
        f"  background-color: {panel_bg};",
        f"  color: {fg};",
        f"  border: 1px solid {panel_border};",
        f"  border-radius: {panel_radius}px;",
        "  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5);",
        "  padding: 12px;",
        "}",
        ".peel-popup-title {",
        f"  font-size: {font_md + 1}px;",
        "  font-weight: 700;",
        f"  color: {fg};",
        "}",
        ".peel-popup-empty {",
        f"  font-size: {font_sm}px;",
        "  font-style: italic;",
        f"  color: {dim};",
        "}",
        "",
        "/* Calendar popup. */",
        ".peel-calendar {",
        f"  color: {fg};",
        f"  font-size: {font_md}px;",
        "}",
        ".peel-calendar header {",
        "  margin-bottom: 6px;",
        "}",
        ".peel-calendar button {",
        "  background-image: none;",
        "  background-color: transparent;",
        "  border: none;",
        "  box-shadow: none;",
        f"  color: {fg};",
        "  min-width: 28px;",
        "  min-height: 28px;",
        "  padding: 2px;",
        "  border-radius: 6px;",
        "}",
        ".peel-calendar button:hover {",
        f"  background-color: {rgba_css(primary, 0.2)};",
        "}",
        ".peel-calendar grid label.day-number {",
        "  padding: 4px 6px;",
        "  border-radius: 6px;",
        "}",
        ".peel-calendar grid label.day-number.other-month {",
        f"  color: {dim};",
        "}",
        ".peel-calendar grid label.day-number:selected {",
        f"  background-color: {primary};",
        f"  color: {background};",
        "  font-weight: 700;",
        "}",
        "",
        "/* Layout chooser popup. */",
        ".peel-layout-popup {",
        "  min-width: 210px;",
        "}",
        ".peel-layout-scroll {",
        "  background-color: transparent;",
        "  border: none;",
        "}",
        "button.peel-layout-item {",
        "  background-image: none;",
        f"  background-color: {surface_soft};",
        "  border: 1px solid transparent;",
        f"  border-radius: {card_radius}px;",
        "  box-shadow: none;",
        "  text-shadow: none;",
        f"  color: {fg};",
        "  padding: 6px 10px;",
        "  min-height: 0;",
        "  outline-style: none;",
        "}",
        "button.peel-layout-item:hover {",
        f"  background-color: {surface_hover};",
        "}",
        "button.peel-layout-item.active {",
        f"  background-color: {rgba_css(primary, 0.2)};",
        f"  border-color: {primary};",
        "}",
        ".peel-layout-item-icon {",
        f"  font-size: {font_lg}px;",
        f"  color: {fg};",
        "}",
        ".peel-layout-item-name {",
        f"  font-size: {font_md}px;",
        f"  color: {fg};",
        "}",
        ".peel-layout-item-sym {",
        f"  font-size: {font_sm}px;",
        "  font-weight: 700;",
        f"  color: {dim};",
        "}",
        "button.peel-layout-item.active label {",
        f"  color: {primary};",
        "  font-weight: 700;",
        "}",
        "",
    ]
