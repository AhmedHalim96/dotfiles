"""Defaults, target directories and the settings sanitizer."""

from __future__ import annotations

import json
from ..modules import MODULE_KEYS, default_layout

COLOR_VARS = {
    "primary": "primary",
    "secondary": "secondary",
    "background": "background",
    "fg": "fg",
    "info": "info",
    "warning": "warning",
    "error": "error",
    "text_dim": "text-dim",
    "green": "green",
    "yellow": "yellow",
    "red": "red",
    "orange": "orange",
    "blue": "blue",
    "bt_blue": "bt-blue",
}
# Unscaled design values. "radius" is the base radius used by $bar-radius.
RADII = {
    "xs": 4,
    "sm": 6,
    "radius": 8,
    "md": 9,
    "lg": 12,
    "xl": 14,
    "panel": 18,
}
FONT_SIZES = {
    "2xs": 9,
    "xs": 10,
    "sm": 11,
    "md": 12,
    "lg": 13,
    "title": 14,
    "xl": 18,
    "hero": 22,
    "2xl": 26,
    "display": 38,
}

MODULE_VARS = {key: f"show_{key}" for key in MODULE_KEYS}
MODULE_VARS["sys_stats"] = "show_sys_stats"

MANGO_COLOR_KEYS = {
    "border": "border_color",
    "focus": "focus_color",
    "urgent": "urgent_color",
    "drop": "drop_color",
    "split": "split_color",
    "maximized": "maximized_screen_color",
    "scratchpad": "scratchpad_color",
    "global": "global_color",
    "overlay": "overlay_color",
    "root": "root_color",
    "shadow": "shadows_color",
}
SCHEME_TYPES = [
    "scheme-tonal-spot",
    "scheme-content",
    "scheme-expressive",
    "scheme-fidelity",
    "scheme-fruit-salad",
    "scheme-monochrome",
    "scheme-neutral",
    "scheme-rainbow",
    "scheme-vibrant",
    "scheme-smart",
]
SCHEME_MODES = ["dark", "light", "smart"]
SCHEME_PREFERS = [
    "saturation",
    "less-saturation",
    "darkness",
    "lightness",
    "value",
    "closest-to-fallback",
]
SCREENSHOT_FORMATS = ["png", "jpg", "webp"]
NOTIFY_URGENCIES = ["low", "normal", "critical"]
RECORD_CONTAINERS = ["mkv", "mp4", "webm"]
RECORD_CODECS = [
    "libx264",
    "libx264rgb",
    "libx265",
    "libvpx-vp9",
    "h264_vaapi",
    "hevc_vaapi",
]
RECORD_PIXEL_FORMATS = ["auto", "yuv420p", "yuv444p", "yuv420p10le"]
RECORD_PRESETS = [
    "ultrafast",
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
    "placebo",
]
RECORD_WEBM_CODEC = "libvpx-vp9"
RECORD_WEBM_AUDIO_CODEC = "libopus"


def record_codec_for_container(container, codec):
    """Keep the selected codec compatible with the container format."""
    normalized = str(container or "").strip().lower().lstrip(".")
    if normalized == "webm" and codec != RECORD_WEBM_CODEC:
        return RECORD_WEBM_CODEC
    return codec
DEFAULT_COMMANDS = {
    "screenshot": {
        "save_dir": "~/Pictures/Screenshots",
        "edit": True,
        "notify": True,
        "clipboard": True,
        "delay": 0,
        "format": "png",
        "grim_cmd": "grim",
        "region_cmd": "slurp -d",
        "freeze_cmd": "wayfreeze",
        "window_info_cmd": "mmsg get focusing-client",
        "editor_cmd": (
            "satty --filename {input} --output-filename {output} "
            "--actions-on-enter save-to-file --early-exit"
        ),
        "editor_writes_output": True,
        "clipboard_copy_cmd": "wl-copy --type {mime}",
        "clipboard_paste_once_flag": "--paste-once",
        "notify_cmd": (
            "notify-send --app-name {app} --urgency normal --icon {icon}"
        ),
        "imagemagick_cmd": "convert {input} {output}",
    },
    "notify": {
        "dedupe_window": 1.0,
        "default_urgency": "normal",
        "default_app_name": "",
        "default_icon": "",
    },
    "record": {
        "save_dir": "",
        "container": "mkv",
        "codec": "libx264",
        "preset": "fast",
        "crf": 22,
        "fps": 0,
        "pixel_format": "auto",
        "audio": True,
        "audio_source": "",
    },
    "bin": {
        "scripts_dir": "~/.local/bin",
        "editor": "",
        "shebang": "#!/usr/bin/env bash",
    },
    "desktop": {
        "applications_dir": "~/.local/share/applications",
        "editor": "",
        "categories": "Utility;",
        "terminal": False,
    },
}
DEFAULT_LAUNCHER = {
    "backend": "fuzzel",
    "width": 560,
    "lines": 12,
    "dmenu_lines": 12,
    "font": "FiraCode Nerd Font:size=11",
    "icon_theme": "Papirus",
    "icon_size": 30,
    "icon_position": "left",
    "border_width": 2,
    "border_radius": 16,
    "opacity": 0.96,
    "anchor": "top",
    "x_margin": 16,
    "y_margin": 180,
    "monitor_positions": {},
    "settings_search": True,
}
DEFAULT_DROIDCAM = {
    "mode": "wifi",
    "ip": "",
    "port": 4747,
    "size": "",
    "device": "",
    "record_dir": "~/Videos/Peel",
    "listen_preview": True,
    "listen_record": False,
}
DEFAULT_DOCK_ITEMS = [
    {"type": "app", "id": "floorp.desktop"},
    {"type": "app", "id": "org.gnome.Nautilus.desktop"},
    {"type": "app", "id": "kitty.desktop"},
    {"type": "separator"},
    {"type": "app", "id": "dev.ahmed.PeelSettings.desktop"},
]
DEFAULT_DOCK = {
    "enabled": True,
    "monitor": "auto",
    "icon_size": 48,
    "autohide": True,
    "reveal_delay": 0.4,
    "hide_delay": 3.0,
    "reveal_zone": 3,
    "opacity": 0.88,
    "magnify": True,
    "magnify_scale": 1.35,
    "running_dots": True,
    "show_clients": True,
    "show_previews": True,
    "items": DEFAULT_DOCK_ITEMS,
}
DEFAULTS = {
    "version": 4,
    "colors": {
        "primary": "#c50ed2",
        "secondary": "#00e8c6",
        "background": "#161925",
        "fg": "#B8B6B4",
        "info": "#0096b1",
        "warning": "#cc5500",
        "error": "#e6133e",
        "text_dim": "#6d707b",
        "green": "#a6e3a1",
        "yellow": "#f9e2af",
        "red": "#f38ba8",
        "orange": "#fab387",
        "blue": "#89b4fa",
        "bt_blue": "#017cf0",
    },
    "bar": {
        "runtime": "eww",
    },
    "notifications": {
        "backend": "gtk",
    },
    "launcher": dict(DEFAULT_LAUNCHER),
    "appearance": {
        "height": 28,
        "margin": 5,
        "margin_bottom": 0,
        "padding": 2,
        "opacity": 0.8,
        "radius_scale": 1.0,
        "font_scale": 1.0,
        "border_width": 2,
        "border_alpha": 0.1,
    },
    "dock": {
        **DEFAULT_DOCK,
        "items": [dict(item) for item in DEFAULT_DOCK_ITEMS],
    },
    "modules": {name: True for name in MODULE_VARS},
    "monitors": [
        {
            "name": "eDP-1",
            "id": 0,
            "window": "bar_0",
            "layout": default_layout("eDP-1"),
        },
        {
            "name": "HDMI-A-1",
            "id": 1,
            "window": "bar_1",
            "layout": default_layout("HDMI-A-1"),
        },
    ],
    # Mango display rules. Empty by default so hand-written monitor_rule
    # entries in conf.d/monitors.conf keep working until the Displays page is
    # configured.
    "displays": [],
    "mango": {
        "border_width": 4,
        "border_radius": 5,
        "gaps_inner": 5,
        "gaps_outer": 5,
        "focused_opacity": 1.0,
        "unfocused_opacity": 1.0,
        "blur": True,
        "shadow": True,
        "colors": {
            "border": "#6d707b",
            "focus": "#c50ed2",
            "urgent": "#e6133e",
            "drop": "#f4acf9",
            "split": "#cc5500",
            "maximized": "#00e8c6",
            "scratchpad": "#0096b1",
            "global": "#dd3ee8",
            "overlay": "#06d6a0",
            "root": "#161925",
            "shadow": "#c50ed2",
        },
    },
    "apps": {
        "kitty": {
            "opacity": 0.9,
            "font_family": "FiraCode Nerd Font",
            "font_size": 11.0,
        },
        "fuzzel": {
            "font": "FiraCode Nerd Font:size=11",
            "width": 60,
            "lines": 15,
            "border_width": 2,
            "border_radius": 12,
            "icon_theme": "Papirus",
        },
        "strata": {"enabled": True, "theme": "peel"},
        "gtk": {
            "enabled": True,
            "generate": True,
            "theme": "Peel-Dark",
            "icon_theme": "Papirus-Dark",
            "font": "Ubuntu Nerd Font 11",
            "dark": True,
        },
        "yazi": {"enabled": True},
        "nvim": {"enabled": True, "transparent": True},
        "zed": {"enabled": True},
        "starship": {"enabled": True},
        "copyq": {"enabled": True, "accent": "primary"},
        "kvantum": {"enabled": True},
        "floorp": {
            "enabled": True,
            "profile": "",
            "accent": "primary",
            "pages": True,
            "page_ignore": [],
        },
        "gtklock": {"enabled": True},
        "sddm": {"enabled": True},
        "limine": {"enabled": True},
        "swaync": {
            "enabled": True,
            "position_x": "right",
            "position_y": "top",
            "width": 500,
            "height": 600,
            "notification_width": 500,
            "timeout": 5,
            "opacity": 0.9,
            "border_radius": 12,
        },
    },
    "commands": DEFAULT_COMMANDS,
    "droidcam": DEFAULT_DROIDCAM,
    "wallpaper": {
        "auto_sync": False,
        "scheme": "scheme-tonal-spot",
        "mode": "dark",
        "prefer": "saturation",
        "last_path": "",
        "last_hash": "",
    },
}
