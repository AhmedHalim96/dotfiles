"""Control-center now-playing card styles."""

from __future__ import annotations

from ....common import rgba_css


def cc_mpris_style(tokens: dict) -> list[str]:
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
        "",
        "/* Now playing card. */",
        ".peel-cc-mpris {",
        "  padding: 8px 10px;",
        f"  background-color: {surface};",
        f"  border: 1px solid {rgba_css(fg, 0.07)};",
        f"  border-radius: {tile_radius}px;",
        "}",
        ".peel-cc-mpris-art {",
        "  min-width: 44px;",
        "  min-height: 44px;",
        f"  border-radius: {card_radius}px;",
        f"  background-color: {rgba_css(primary, 0.12)};",
        f"  border: 1px solid {rgba_css(primary, 0.28)};",
        "}",
        ".peel-cc-mpris-art-img {",
        f"  border-radius: {card_radius}px;",
        "}",
        ".peel-cc-mpris-art-fallback {",
        f"  font-size: {font_xl}px;",
        f"  color: {rgba_css(primary, 0.85)};",
        "}",
        ".peel-cc-mpris-player-badge {",
        f"  font-size: {font_xs}px;",
        "  padding: 1px;",
        "  border-radius: 99px;",
        f"  background-color: {rgba_css(background, 0.96)};",
        f"  border: 1px solid {rgba_css(fg, 0.22)};",
        "}",
        ".peel-cc-mpris-player-icon {",
        f"  font-size: {font_xs}px;",
        f"  color: {fg};",
        "}",
        ".peel-cc-mpris-title {",
        f"  font-size: {font_sm}px;",
        "  font-weight: 700;",
        f"  color: {fg};",
        "}",
        ".peel-cc-mpris-artist {",
        f"  font-size: {font_xs}px;",
        "  font-weight: 500;",
        f"  color: {dim};",
        "}",
        ".peel-cc-mpris-seek trough {",
        "  min-height: 4px;",
        "}",
        ".peel-cc-mpris-seek slider {",
        "  min-width: 10px;",
        "  min-height: 10px;",
        "  margin: -3px 0;",
        "}",
        ".peel-cc-mpris-time {",
        f"  font-size: {font_xs}px;",
        "  font-weight: 600;",
        f"  color: {dim};",
        "}",
        "button.peel-cc-mpris-button {",
        f"  background-color: {rgba_css(fg, 0.06)};",
        "  border-radius: 8px;",
        "  padding: 5px 7px;",
        "}",
        "button.peel-cc-mpris-button:hover {",
        f"  background-color: {rgba_css(primary, 0.2)};",
        "}",
        "button.peel-cc-mpris-button:hover .peel-cc-mpris-button-label {",
        f"  color: {primary};",
        "}",
        ".peel-cc-mpris-button-label {",
        f"  font-size: {font_md}px;",
        f"  color: {dim};",
        "}",
        "button.peel-cc-mpris-button.mode {",
        "  padding: 4px 6px;",
        "}",
        "button.peel-cc-mpris-button.mode .peel-cc-mpris-button-label {",
        f"  font-size: {font_sm}px;",
        "}",
        "button.peel-cc-mpris-button.mode.active {",
        f"  background-color: {rgba_css(primary, 0.14)};",
        "}",
        "button.peel-cc-mpris-button.mode.active .peel-cc-mpris-button-label {",
        f"  color: {primary};",
        "}",
        "button.peel-cc-mpris-button.play {",
        f"  background-color: {rgba_css(primary, 0.14)};",
        f"  border: 1px solid {rgba_css(primary, 0.35)};",
        "}",
        "button.peel-cc-mpris-button.play:hover {",
        f"  background-color: {rgba_css(primary, 0.24)};",
        "}",
        "button.peel-cc-mpris-button.play .peel-cc-mpris-button-label {",
        f"  color: {primary};",
        "}",
        "button.peel-cc-mpris-dot {",
        "  min-width: 6px;",
        "  min-height: 6px;",
        "  padding: 0;",
        "  border-radius: 99px;",
        f"  background-color: {rgba_css(fg, 0.22)};",
        "}",
        "button.peel-cc-mpris-dot:hover {",
        f"  background-color: {rgba_css(primary, 0.65)};",
        "}",
        "button.peel-cc-mpris-dot.active {",
        "  min-width: 16px;",
        f"  background-color: {primary};",
        "}",
        "",
    ]
    return lines
    return lines
