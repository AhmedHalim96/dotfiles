"""Control-center panel base, home page and tile styles."""

from __future__ import annotations

from ....common import rgba_css


def cc_home_style(tokens: dict) -> list[str]:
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
        "/* Control-center panel base and generic buttons. */",
        "button.peel-cc-button {",
        "  background-image: none;",
        "  background-color: transparent;",
        "  border: none;",
        "  box-shadow: none;",
        "  text-shadow: none;",
        "  -gtk-icon-shadow: none;",
        f"  color: {fg};",
        "  min-height: 0;",
        "  min-width: 0;",
        "  padding: 0;",
        "  outline-style: none;",
        "}",
        "button.peel-cc-button:hover {",
        f"  background-color: {surface_soft};",
        "}",
        "",
        "/* Home page. */",
        ".peel-cc-hero {",
        "  padding: 2px 2px 4px 2px;",
        "}",
        ".peel-cc-hero-time {",
        f"  font-size: {font_hero}px;",
        "  font-weight: 800;",
        f"  color: {fg};",
        "}",
        ".peel-cc-hero-date {",
        f"  font-size: {font_sm}px;",
        "  font-weight: 600;",
        f"  color: {dim};",
        "}",
        "button.peel-cc-header-button {",
        f"  background-color: {rgba_css(primary, 0.12)};",
        f"  border: 1px solid {rgba_css(primary, 0.35)};",
        f"  border-radius: {card_radius}px;",
        "  padding: 4px 6px;",
        "}",
        "button.peel-cc-header-button:hover {",
        f"  background-color: {rgba_css(primary, 0.22)};",
        f"  border-color: {rgba_css(primary, 0.55)};",
        "}",
        ".peel-cc-header-icon {",
        f"  font-size: {font_title}px;",
        f"  color: {rgba_css(primary, 0.75)};",
        "}",
    ]
    tile_states = [
        ("wifi", ("active", "on"), secondary),
        ("bt", ("active", "on"), bt_blue),
        ("sound", ("on",), primary),
        ("brightness", ("on",), yellow),
        ("battery", ("charging", "full", "connected"), green),
        ("battery", ("discharging",), blue),
        ("battery", ("low",), warning),
        ("battery", ("critical",), error),
        ("notifications", ("active",), primary),
        ("notifications", ("on",), blue),
    ]
    lines += [
        "",
        "/* Tiles. */",
        "button.peel-cc-tile {",
        f"  background-color: {surface};",
        f"  border: 1px solid {rgba_css(fg, 0.07)};",
        f"  border-radius: {tile_radius}px;",
        "  padding: 10px 12px;",
        "}",
        "button.peel-cc-tile:hover {",
        f"  background-color: {surface_hover};",
        f"  border-color: {rgba_css(fg, 0.16)};",
        "}",
        ".peel-cc-tile-icon {",
        f"  font-size: {font_xl}px;",
        f"  color: {rgba_css(fg, 0.78)};",
        "}",
        ".peel-cc-tile-title {",
        f"  font-size: {font_md}px;",
        "  font-weight: 700;",
        f"  color: {fg};",
        "}",
        ".peel-cc-tile-sub {",
        f"  font-size: {font_sm}px;",
        "  font-weight: 500;",
        f"  color: {dim};",
        "}",
    ]
    for accent, states, accent_color in tile_states:
        selectors = ", ".join(
            f".peel-cc-tile.{accent}.{state}" for state in states
        )
        label_selectors = ", ".join(
            f"{selector} .peel-cc-tile-icon, {selector} .peel-cc-tile-title"
            for selector in (
                f".peel-cc-tile.{accent}.{state}" for state in states
            )
        )
        sub_selectors = ", ".join(
            f".peel-cc-tile.{accent}.{state} .peel-cc-tile-sub"
            for state in states
        )
        lines += [
            f"{selectors} {{",
            f"  background-color: {rgba_css(accent_color, 0.14)};",
            f"  border-color: {rgba_css(accent_color, 0.42)};",
            "}",
            f"{label_selectors} {{",
            f"  color: {accent_color};",
            "}",
            f"{sub_selectors} {{",
            f"  color: {rgba_css(accent_color, 0.72)};",
            "}",
        ]
    return lines
