"""kitty include fragment."""

from __future__ import annotations

from ..common import (
    ensure_contrast,
    fmt_number,
    hex_to_hsl,
    hsl_to_hex,
    hue_distance,
    mix_hex,
    readable_on,
    relative_luminance,
)

# ANSI text needs comfortable contrast, not merely the 4.5:1 minimum.
MIN_CONTRAST = 5.0
BRIGHT_STEP = 0.12
MAGENTA_HUE = 315.0
CYAN_HUE = 190.0
MIN_HUE_GAP = 25.0
# Largest per-channel difference (0-255) that still counts as "the same colour".
MIN_COLOR_DISTANCE = 36


def _brighten(value: str, background: str) -> str:
    """Return the bright variant of an ANSI colour, still readable on the background."""
    hue, saturation, lightness = hex_to_hsl(value)
    step = BRIGHT_STEP if relative_luminance(background) < 0.5 else -BRIGHT_STEP
    return ensure_contrast(
        hsl_to_hex(hue, saturation, lightness + step), background, MIN_CONTRAST
    )


def _channel_distance(first: str, second: str) -> int:
    """Largest per-channel difference between two #rrggbb colours."""
    return max(
        abs(int(first[i : i + 2], 16) - int(second[i : i + 2], 16))
        for i in (1, 3, 5)
    )


def _collides(value: str, taken: list[str]) -> bool:
    return any(_channel_distance(value, other) < MIN_COLOR_DISTANCE for other in taken)


def _cyan(colors: dict, background: str, taken: list[str]) -> str:
    """Pick the palette colour closest to cyan that is not another blue."""
    best = ""
    best_distance = 360.0
    for key in ("info", "bt_blue", "secondary"):
        value = ensure_contrast(colors[key], background, MIN_CONTRAST)
        hue, saturation, _ = hex_to_hsl(value)
        if saturation < 0.15 or _collides(value, taken):
            continue
        distance = hue_distance(hue, CYAN_HUE)
        if distance < best_distance:
            best = value
            best_distance = distance
    if best:
        return best

    # No usable cyan in the palette: synthesise a saturated one from the info
    # accent so it does not read as another blue.
    _, saturation, lightness = hex_to_hsl(colors["info"])
    saturation = max(0.55, min(0.75, saturation))
    candidate = ""
    for delta in (0.0, -0.08, 0.08, -0.16, 0.16):
        candidate = ensure_contrast(
            hsl_to_hex(CYAN_HUE, saturation, lightness + delta),
            background,
            MIN_CONTRAST,
        )
        if not _collides(candidate, taken):
            return candidate
    return candidate


def _magenta(colors: dict, background: str, taken: list[str]) -> str:
    """Pick a magenta accent that cannot be confused with the other ANSI hues."""
    existing_hues = [hex_to_hsl(value)[0] for value in taken]
    for key in ("secondary", "primary"):
        value = ensure_contrast(colors[key], background, MIN_CONTRAST)
        hue, saturation, _ = hex_to_hsl(value)
        if saturation < 0.2 or hue_distance(hue, MAGENTA_HUE) > 45.0:
            continue
        if _collides(value, taken):
            continue
        if all(hue_distance(hue, other) >= MIN_HUE_GAP for other in existing_hues):
            return value

    # Material schemes rarely expose a magenta accent, so synthesise one from
    # the secondary accent and match the lightness of the semantic ANSI hues.
    _, saturation, _ = hex_to_hsl(colors["secondary"])
    saturation = max(0.5, min(0.75, saturation))
    lightness = sorted(
        hex_to_hsl(colors[key])[2] for key in ("red", "green", "blue")
    )[1]
    candidate = ""
    for delta in (0.0, -0.08, 0.08, -0.16, 0.16):
        candidate = ensure_contrast(
            hsl_to_hex(MAGENTA_HUE, saturation, lightness + delta),
            background,
            MIN_CONTRAST,
        )
        if not _collides(candidate, taken):
            return candidate
    return candidate


def ansi_palette(settings: dict) -> dict[str, str]:
    """Resolve the shared palette into readable ANSI terminal colors."""
    colors = settings["colors"]
    background = colors["background"]
    foreground = ensure_contrast(colors["fg"], background, 7.0)
    dim = ensure_contrast(colors["text_dim"], background, 5.0)

    resolved: dict[str, str] = {}
    taken: list[str] = []
    for name in ("red", "green", "yellow", "blue"):
        value = ensure_contrast(colors[name], background, MIN_CONTRAST)
        resolved[name] = value
        taken.append(value)

    resolved["cyan"] = _cyan(colors, background, taken)
    taken.append(resolved["cyan"])
    resolved["magenta"] = _magenta(colors, background, taken)

    palette = {
        "black": background,
        "red": resolved["red"],
        "green": resolved["green"],
        "yellow": resolved["yellow"],
        "blue": resolved["blue"],
        "magenta": resolved["magenta"],
        "cyan": resolved["cyan"],
        "white": foreground,
        "bright_black": dim,
        "bright_white": _brighten(foreground, background),
    }
    for name in ("red", "green", "yellow", "blue", "magenta", "cyan"):
        palette[f"bright_{name}"] = _brighten(resolved[name], background)
    return palette


def kitty_conf(settings: dict) -> str:
    colors = settings["colors"]
    kitty = settings["apps"]["kitty"]
    background = colors["background"]
    palette = ansi_palette(settings)
    foreground = palette["white"]

    color_map = {
        0: palette["black"],
        1: palette["red"],
        2: palette["green"],
        3: palette["yellow"],
        4: palette["blue"],
        5: palette["magenta"],
        6: palette["cyan"],
        7: palette["white"],
        8: palette["bright_black"],
        9: palette["bright_red"],
        10: palette["bright_green"],
        11: palette["bright_yellow"],
        12: palette["bright_blue"],
        13: palette["bright_magenta"],
        14: palette["bright_cyan"],
        15: palette["bright_white"],
    }

    accent = ensure_contrast(colors["primary"], background, 3.0)
    accent_text = readable_on(accent, background, foreground)
    url = ensure_contrast(colors["info"], background, 4.5)

    lines = [
        "# Generated by ~/.config/peel-settings/gen_config.py",
        "# Included last from kitty.conf.",
        "# Do not edit by hand: your changes will be overwritten.",
        "",
        f"background {background}",
        f"foreground {foreground}",
        f"cursor {accent}",
        f"cursor_text_color {accent_text}",
        f"selection_background {accent}",
        f"selection_foreground {accent_text}",
        f"url_color {url}",
        f"active_border_color {accent}",
        f"inactive_border_color {mix_hex(background, foreground, 0.25)}",
        f"active_tab_foreground {accent_text}",
        f"active_tab_background {accent}",
        f"inactive_tab_foreground {foreground}",
        f"inactive_tab_background {mix_hex(background, foreground, 0.12)}",
        "",
        f"background_opacity {fmt_number(kitty['opacity'])}",
        f"font_family {kitty['font_family']}",
        f"font_size {fmt_number(kitty['font_size'])}",
        "",
    ]
    for index in sorted(color_map):
        lines.append(f"color{index} {color_map[index]}")
    lines.append("")
    return "\n".join(lines)
