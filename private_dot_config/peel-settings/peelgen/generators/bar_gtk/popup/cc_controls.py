"""Control-center Bluetooth, slider and chip styles."""

from __future__ import annotations

from ....common import rgba_css


def cc_controls_style(tokens: dict) -> list[str]:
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
        "/* Bluetooth device rows. */",
        ".peel-cc-bt-item {",
        "  padding: 4px;",
        f"  background-color: {surface};",
        "  border: 1px solid transparent;",
        f"  border-radius: {card_radius}px;",
        "}",
        ".peel-cc-bt-item.connected {",
        f"  background-color: {rgba_css(bt_blue, 0.12)};",
        f"  border-color: {rgba_css(bt_blue, 0.35)};",
        "}",
        ".peel-cc-bt-item.connected .peel-cc-list-name {",
        "  font-weight: 700;",
        "}",
        "button.peel-cc-bt-main {",
        "  border-radius: 8px;",
        "  padding: 2px;",
        "}",
        "button.peel-cc-bt-main:hover {",
        f"  background-color: {rgba_css(fg, 0.05)};",
        "}",
        "button.peel-cc-mini-button {",
        f"  background-color: {rgba_css(fg, 0.06)};",
        "  border-radius: 6px;",
        "  padding: 4px 6px;",
        "}",
        "button.peel-cc-mini-button:hover {",
        f"  background-color: {surface_hover};",
        f"  color: {fg};",
        "}",
        ".peel-cc-mini-inner {",
        f"  font-size: {font_sm}px;",
        f"  color: {dim};",
        "}",
        "button.peel-cc-mini-button.trusted .peel-cc-mini-inner {",
        f"  color: {green};",
        "}",
        "button.peel-cc-mini-button.connect:hover .peel-cc-mini-inner,",
        "button.peel-cc-mini-button.connect.connected .peel-cc-mini-inner {",
        f"  color: {bt_blue};",
        "}",
        "button.peel-cc-mini-button.remove:hover .peel-cc-mini-inner {",
        f"  color: {error};",
        "}",
        "",
        "/* Sliders and chips. */",
        ".peel-cc-slider-block {",
        "  padding: 10px 12px;",
        f"  background-color: {surface};",
        f"  border: 1px solid {border_soft};",
        f"  border-radius: {card_radius}px;",
        "}",
        ".peel-cc-slider-value {",
        f"  font-size: {font_sm}px;",
        "  font-weight: 800;",
        f"  color: {primary};",
        "}",
        ".peel-cc-slider-foot label {",
        f"  font-size: {font_xs}px;",
        "  font-weight: 600;",
        f"  color: {dim};",
        "}",
        ".peel-cc-scale {",
        "  padding: 2px 0;",
        "}",
        ".peel-cc-scale trough {",
        "  min-height: 6px;",
        "  border-radius: 6px;",
        f"  background-color: {rgba_css(fg, 0.12)};",
        "  border: none;",
        "}",
        ".peel-cc-scale highlight {",
        "  border-radius: 6px;",
        f"  background-color: {primary};",
        "}",
        ".peel-cc-scale slider {",
        "  min-width: 14px;",
        "  min-height: 14px;",
        "  margin: -4px 0;",
        "  border-radius: 999px;",
        f"  background-color: {fg};",
        f"  border: 2px solid {primary};",
        "}",
        "button.peel-cc-chip {",
        f"  background-color: {surface_soft};",
        f"  border: 1px solid {rgba_css(fg, 0.1)};",
        f"  border-radius: {card_radius}px;",
        "  padding: 7px 10px;",
        "}",
        "button.peel-cc-chip:hover {",
        f"  background-color: {rgba_css(primary, 0.2)};",
        f"  border-color: {rgba_css(primary, 0.45)};",
        "}",
        ".peel-cc-chip-label {",
        f"  font-size: {font_sm}px;",
        "  font-weight: 700;",
        f"  color: {fg};",
        "}",
        "",
    ]
