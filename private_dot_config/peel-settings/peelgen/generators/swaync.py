"""SwayNC CSS block and config keys."""

from __future__ import annotations

from ..common import fmt_number, mix_hex, rgb_components, rgba_css

SWAYNC_BEGIN = "/* >>> peel-settings theme (generated) */"
SWAYNC_END = "/* <<< peel-settings theme */"


def swaync_style_block(settings: dict) -> str:
    colors = settings["colors"]
    swaync = settings["apps"]["swaync"]
    background = colors["background"]
    foreground = colors["fg"]
    primary = colors["primary"]
    error = colors["error"]
    hover = mix_hex(background, foreground, 0.08)
    lines = [
        SWAYNC_BEGIN,
        ":root {",
        f"  --cc-bg: {rgba_css(background, swaync['opacity'])};",
        f"  --noti-bg: {rgb_components(background)};",
        f"  --noti-bg-alpha: {fmt_number(swaync['opacity'])};",
        f"  --noti-bg-hover: {hover};",
        f"  --noti-bg-focus: {rgba_css(primary, 0.2)};",
        f"  --noti-border-color: {rgba_css(primary, 0.4)};",
        f"  --noti-close-bg: {rgba_css(error, 0.2)};",
        f"  --noti-close-bg-hover: {error};",
        f"  --text-color: {foreground};",
        f"  --text-color-disabled: {colors['text_dim']};",
        f"  --bg-selected: {primary};",
        f"  --border-radius: {swaync['border_radius']}px;",
        "}",
        "",
        f"@define-color cc-bg {rgba_css(background, swaync['opacity'])};",
        f"@define-color noti-bg {rgba_css(background, swaync['opacity'])};",
        f"@define-color noti-border-color {rgba_css(primary, 0.4)};",
        f"@define-color text-color {foreground};",
        f"@define-color bg-selected {primary};",
        SWAYNC_END,
    ]
    return "\n".join(lines)


def swaync_config(settings: dict, existing: dict | None = None) -> dict:
    config = existing if isinstance(existing, dict) else {}
    swaync = settings["apps"]["swaync"]
    config.update(
        {
            "positionX": swaync["position_x"],
            "positionY": swaync["position_y"],
            "control-center-width": swaync["width"],
            "control-center-height": swaync["height"],
            "notification-window-width": swaync["notification_width"],
            "timeout": swaync["timeout"],
        }
    )
    return config
