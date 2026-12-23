"""Control-center battery, notification and power styles."""

from __future__ import annotations

from ....common import rgba_css


def cc_pages_style(tokens: dict) -> list[str]:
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
    lines = [
        "/* Battery page. */",
        ".peel-cc-battery-hero {",
        "  padding: 12px 14px;",
        f"  background-color: {rgba_css(green, 0.08)};",
        f"  border: 1px solid {rgba_css(green, 0.25)};",
        f"  border-radius: {tile_radius}px;",
        "}",
        ".peel-cc-battery-hero.discharging {",
        f"  background-color: {rgba_css(blue, 0.06)};",
        f"  border-color: {rgba_css(blue, 0.22)};",
        "}",
        ".peel-cc-battery-hero.low {",
        f"  background-color: {rgba_css(warning, 0.08)};",
        f"  border-color: {rgba_css(warning, 0.28)};",
        "}",
        ".peel-cc-battery-hero.critical {",
        f"  background-color: {rgba_css(error, 0.09)};",
        f"  border-color: {rgba_css(error, 0.32)};",
        "}",
        ".peel-cc-battery-hero.unknown {",
        f"  background-color: {rgba_css(dim, 0.06)};",
        f"  border-color: {rgba_css(dim, 0.22)};",
        "}",
        ".peel-cc-battery-icon {",
        f"  font-size: {font_display}px;",
        f"  color: {green};",
        "}",
        ".peel-cc-battery-icon.discharging {",
        f"  color: {blue};",
        "}",
        ".peel-cc-battery-icon.low {",
        f"  color: {warning};",
        "}",
        ".peel-cc-battery-icon.critical {",
        f"  color: {error};",
        "}",
        ".peel-cc-battery-icon.unknown {",
        f"  color: {dim};",
        "}",
        ".peel-cc-battery-big {",
        f"  font-size: {font_2xl}px;",
        "  font-weight: 800;",
        f"  color: {fg};",
        "}",
        ".peel-cc-battery-sub {",
        f"  font-size: {font_xs}px;",
        "  font-weight: 600;",
        f"  color: {dim};",
        "}",
        "button.peel-cc-list-item.power-saver.active {",
        f"  background-color: {rgba_css(green, 0.16)};",
        f"  border-color: {rgba_css(green, 0.45)};",
        "}",
        "button.peel-cc-list-item.balanced.active {",
        f"  background-color: {rgba_css(yellow, 0.16)};",
        f"  border-color: {rgba_css(yellow, 0.45)};",
        "}",
        "button.peel-cc-list-item.performance.active {",
        f"  background-color: {rgba_css(error, 0.16)};",
        f"  border-color: {rgba_css(error, 0.45)};",
        "}",
        "",
        "/* Notifications page. */",
        ".peel-cc-notif-card {",
        "  padding: 14px;",
        f"  background-color: {rgba_css(blue, 0.08)};",
        f"  border: 1px solid {rgba_css(blue, 0.22)};",
        f"  border-radius: {tile_radius}px;",
        "}",
        ".peel-cc-notif-count {",
        f"  font-size: {font_2xl}px;",
        "  font-weight: 800;",
        f"  color: {blue};",
        "}",
        ".peel-cc-notif-label {",
        f"  font-size: {font_xs}px;",
        "  font-weight: 600;",
        f"  color: {dim};",
        "}",
        "",
        "/* Power page. */",
        "button.peel-cc-power-action {",
        "  padding: 10px 6px;",
        f"  background-color: {surface};",
        f"  border: 1px solid {border_soft};",
        f"  border-radius: {card_radius}px;",
        "}",
        "button.peel-cc-power-action:hover {",
        f"  background-color: {surface_hover};",
        "}",
        ".peel-cc-power-icon {",
        f"  font-size: {font_xl}px;",
        f"  color: {rgba_css(fg, 0.8)};",
        "}",
        ".peel-cc-power-text {",
        f"  font-size: {font_xs}px;",
        "  font-weight: 700;",
        f"  color: {fg};",
        "}",
    ]
    power_accents = (
        ("lock", green),
        ("suspend", yellow),
        ("reboot", secondary),
        ("shutdown", error),
        ("logout", error),
    )
    for variant, accent in power_accents:
        lines += [
            f"button.peel-cc-power-action.{variant}:hover {{",
            f"  background-color: {rgba_css(accent, 0.16)};",
            f"  border-color: {rgba_css(accent, 0.45)};",
            "}",
            f"button.peel-cc-power-action.{variant}:hover .peel-cc-power-icon {{",
            f"  color: {accent};",
            "}",
        ]
    return lines
