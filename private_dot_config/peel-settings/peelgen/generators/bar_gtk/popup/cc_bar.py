"""Control-center bar indicator styles."""

from __future__ import annotations

from ....common import rgba_css


def cc_bar_style(tokens: dict) -> list[str]:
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
        "/* Control-center bar indicator. */",
        "button.peel-cc-bar {",
        "  background-image: none;",
        "  background-color: transparent;",
        "  border: none;",
        "  box-shadow: none;",
        "  min-height: 0;",
        "  padding: 0 4px;",
        "}",
        ".peel-cc-bar-icon {",
        f"  font-size: {font_lg}px;",
        f"  color: {dim};",
        "}",
        ".peel-cc-bar-icon.wifi.active {",
        f"  color: {secondary};",
        "}",
        ".peel-cc-bar-icon.wifi.on {",
        f"  color: {rgba_css(secondary, 0.75)};",
        "}",
        ".peel-cc-bar-icon.bt.active {",
        f"  color: {bt_blue};",
        "}",
        ".peel-cc-bar-icon.bt.on {",
        f"  color: {rgba_css(bt_blue, 0.75)};",
        "}",
        ".peel-cc-bar-icon.vol {",
        f"  color: {primary};",
        "}",
        ".peel-cc-bar-icon.vol.muted {",
        f"  color: {error};",
        "}",
        ".peel-cc-bar-icon.battery.charging,",
        ".peel-cc-bar-icon.battery.full,",
        ".peel-cc-bar-icon.battery.connected {",
        f"  color: {green};",
        "}",
        ".peel-cc-bar-icon.battery.discharging {",
        f"  color: {blue};",
        "}",
        ".peel-cc-bar-icon.battery.low {",
        f"  color: {warning};",
        "}",
        ".peel-cc-bar-icon.battery.critical {",
        f"  color: {error};",
        "}",
        ".peel-cc-bar-icon.profile.performance {",
        f"  color: {warning};",
        "}",
        ".peel-cc-bar-icon.profile.balanced {",
        f"  color: {primary};",
        "}",
        ".peel-cc-bar-icon.profile.power-saver {",
        f"  color: {green};",
        "}",
        ".peel-cc-bar-icon.notif.unread {",
        f"  color: {blue};",
        "}",
        ".peel-cc-bar-icon.notif.muted {",
        f"  color: {dim};",
        "}",
        ".peel-cc-bar-count {",
        f"  font-size: {font_xs}px;",
        "  font-weight: 800;",
        f"  color: {primary};",
        "}",
        ".peel-cc-bar-chevron {",
        f"  font-size: {font_sm}px;",
        f"  color: {dim};",
        "}",
        "",
    ]
