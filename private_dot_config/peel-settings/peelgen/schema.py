"""Defaults, target directories and the settings sanitizer."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .common import (
    clamp_float,
    clamp_int,
    color,
    deep_merge,
    normalize_domains,
    text,
)
from .modules import MODULE_KEYS, SLOTS, default_layout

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
    "wallpaper": {
        "auto_sync": False,
        "scheme": "scheme-tonal-spot",
        "mode": "dark",
        "prefer": "saturation",
        "last_path": "",
        "last_hash": "",
    },
}


@dataclass


class TargetDirs:
    eww: Path = field(default_factory=lambda: Path.home() / ".config/eww")
    mango: Path = field(default_factory=lambda: Path.home() / ".config/mango")
    kitty: Path = field(default_factory=lambda: Path.home() / ".config/kitty")
    fuzzel: Path = field(default_factory=lambda: Path.home() / ".config/fuzzel")
    strata: Path = field(default_factory=lambda: Path.home() / ".config/strata")
    yazi: Path = field(default_factory=lambda: Path.home() / ".config/yazi")
    nvim: Path = field(default_factory=lambda: Path.home() / ".config/nvim")
    copyq: Path = field(default_factory=lambda: Path.home() / ".config/copyq")
    swaync: Path = field(default_factory=lambda: Path.home() / ".config/swaync")
    bar: Path = field(default_factory=lambda: Path.home() / ".config/peel-bar")
    dock: Path = field(default_factory=lambda: Path.home() / ".config/peel-dock")
    peel: Path = field(default_factory=lambda: Path.home() / ".config/peel")
    kvantum: Path = field(default_factory=lambda: Path.home() / ".config/Kvantum")
    gtklock: Path = field(default_factory=lambda: Path.home() / ".config/gtklock")
    themes: Path = field(default_factory=lambda: Path.home() / ".local/share/themes")
    gtk3: Path = field(default_factory=lambda: Path.home() / ".config/gtk-3.0")
    gtk4: Path = field(default_factory=lambda: Path.home() / ".config/gtk-4.0")
    systemd_user: Path = field(
        default_factory=lambda: Path.home() / ".config/systemd/user"
    )
    runtime: Path = field(
        default_factory=lambda: Path.home() / ".local/share/peel-settings"
    )
    floorp_base: Path = field(default_factory=lambda: Path.home() / ".floorp")
    floorp: Path | None = None

    def __post_init__(self):
        if self.floorp is None:
            self.floorp = floorp_profile_dirs(self.floorp_base)


def floorp_profile_dirs(base: Path, override: str = "") -> Path | None:
    """Resolve the active Floorp profile, or a pinned relative/absolute path."""
    base = base.expanduser()
    if override:
        candidate = Path(override).expanduser()
        if not candidate.is_absolute():
            candidate = base / candidate
        return candidate if candidate.is_dir() else None

    profiles_ini = base / "profiles.ini"
    names: dict[str, str] = {}
    default = ""
    fallback = ""
    try:
        text = profiles_ini.read_text(encoding="utf-8")
    except OSError:
        text = ""
    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if section.startswith("Profile") and key == "Path":
            names[section] = value
            if not fallback:
                fallback = value
        elif section.startswith("Install") and key == "Default":
            default = value
        elif section == "General" and key == "Default":
            default = default or value

    for relative in (default, fallback):
        if not relative:
            continue
        candidate = Path(relative).expanduser()
        if not candidate.is_absolute():
            candidate = base / candidate
        if (candidate / "prefs.js").exists():
            return candidate

    try:
        candidates = [
            child
            for child in base.iterdir()
            if child.is_dir() and (child / "prefs.js").exists()
        ]
    except OSError:
        return None
    if not candidates:
        return None
    return max(candidates, key=lambda path: (path / "prefs.js").stat().st_mtime)


def resolve_floorp(dirs: TargetDirs, settings: dict) -> Path | None:
    profile = ((settings.get("apps") or {}).get("floorp") or {}).get("profile") or ""
    if profile:
        dirs.floorp = floorp_profile_dirs(dirs.floorp_base, profile)
    elif dirs.floorp is None:
        dirs.floorp = floorp_profile_dirs(dirs.floorp_base)
    return dirs.floorp


def load_settings(path: Path) -> dict:
    if not path.exists():
        return json.loads(json.dumps(DEFAULTS))
    with path.open(encoding="utf-8") as handle:
        loaded = json.load(handle)
    return sanitize(deep_merge(json.loads(json.dumps(DEFAULTS)), loaded))


def _sanitize_layout(raw: dict, monitor_name: str) -> dict[str, list[str]]:
    """Keep ordered slot lists; drop unknown, duplicate or malformed entries."""
    del monitor_name
    layout = {slot: [] for slot in SLOTS}
    seen: set[str] = set()
    for slot in SLOTS:
        values = raw.get(slot)
        if not isinstance(values, list):
            continue
        for value in values:
            if (
                isinstance(value, str)
                and value in MODULE_KEYS
                and value not in seen
            ):
                layout[slot].append(value)
                seen.add(value)
    return layout


def _layout_from_legacy(
    monitor_name: str, legacy_modules: dict
) -> dict[str, list[str]]:
    """Preserve the old global module switches until a layout is saved."""
    layout = default_layout(monitor_name)
    if not legacy_modules:
        return layout
    for slot in SLOTS:
        layout[slot] = [
            key for key in layout[slot] if bool(legacy_modules.get(key, True))
        ]
    if not bool(legacy_modules.get("sys_stats", True)):
        for slot in SLOTS:
            layout[slot] = [
                key
                for key in layout[slot]
                if key not in ("ram", "cpu", "weather")
            ]
    else:
        for key in ("ram", "cpu", "weather"):
            if not bool(legacy_modules.get(key, True)):
                for slot in SLOTS:
                    layout[slot] = [m for m in layout[slot] if m != key]
    return layout


def _modules_from_layouts(monitors: list[dict]) -> dict[str, bool]:
    """Derive the legacy modules map so older readers stay coherent."""
    present = {
        key
        for monitor in monitors
        for slot in SLOTS
        for key in (monitor.get("layout") or {}).get(slot, [])
    }
    modules = {name: name in present for name in MODULE_KEYS}
    modules["sys_stats"] = any(
        modules[key] for key in ("ram", "cpu", "weather")
    )
    return modules


def _clean_dock_item(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    kind = raw.get("type")
    if kind == "separator":
        return {"type": "separator"}
    if kind == "app":
        desktop_id = text(raw.get("id"), "", 200)
        if (
            not desktop_id
            or "/" in desktop_id
            or "\\" in desktop_id
            or "\n" in desktop_id
            or "\r" in desktop_id
            or not desktop_id.endswith(".desktop")
        ):
            return None
        return {"type": "app", "id": desktop_id}
    if kind == "command":
        command = text(raw.get("command"), "", 500)
        if not command or "\n" in command or "\r" in command:
            return None
        return {
            "type": "command",
            "name": text(raw.get("name"), "Command", 80),
            "icon": text(raw.get("icon"), "application-x-executable", 200),
            "command": command,
        }
    return None


def _sanitize_dock(raw: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    items = raw.get("items")
    if isinstance(items, list):
        cleaned: list[dict] = []
        seen_apps: set[str] = set()
        for entry in items[:64]:
            item = _clean_dock_item(entry)
            if item is None:
                continue
            if item["type"] == "app":
                if item["id"] in seen_apps:
                    continue
                seen_apps.add(item["id"])
            cleaned.append(item)
    else:
        cleaned = [dict(item) for item in DEFAULT_DOCK_ITEMS]
    monitor = text(raw.get("monitor"), "auto", 80) or "auto"
    if "\n" in monitor or "\r" in monitor:
        monitor = "auto"
    return {
        "enabled": bool(raw.get("enabled", True)),
        "monitor": monitor,
        "icon_size": clamp_int(raw.get("icon_size"), 24, 96, 48),
        "autohide": bool(raw.get("autohide", True)),
        "reveal_delay": round(
            clamp_float(raw.get("reveal_delay"), 0.0, 5.0, 0.4), 1
        ),
        "hide_delay": round(clamp_float(raw.get("hide_delay"), 0.5, 30.0, 3.0), 1),
        "reveal_zone": clamp_int(raw.get("reveal_zone"), 1, 12, 3),
        "opacity": round(clamp_float(raw.get("opacity"), 0.3, 1.0, 0.88), 2),
        "magnify": bool(raw.get("magnify", True)),
        "magnify_scale": round(
            clamp_float(raw.get("magnify_scale"), 1.0, 1.8, 1.35), 2
        ),
        "running_dots": bool(raw.get("running_dots", True)),
        "show_clients": bool(raw.get("show_clients", True)),
        "items": cleaned,
    }


def _sanitize_commands(raw: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    shot = raw.get("screenshot") if isinstance(raw.get("screenshot"), dict) else {}
    notify = raw.get("notify") if isinstance(raw.get("notify"), dict) else {}
    record = raw.get("record") if isinstance(raw.get("record"), dict) else {}
    scripts = raw.get("bin") if isinstance(raw.get("bin"), dict) else {}
    desktop = raw.get("desktop") if isinstance(raw.get("desktop"), dict) else {}

    def line(value, fallback, max_len=500):
        cleaned = text(value, fallback, max_len)
        return cleaned.replace("\n", " ").replace("\r", " ")

    defaults = DEFAULT_COMMANDS
    shot_defaults = defaults["screenshot"]
    notify_defaults = defaults["notify"]
    record_defaults = defaults["record"]
    bin_defaults = defaults["bin"]
    desktop_defaults = defaults["desktop"]

    shot_format = shot.get("format")
    urgency = notify.get("default_urgency")
    container = record.get("container")
    codec = record.get("codec")
    preset = record.get("preset")
    pixel_format = record.get("pixel_format")

    return {
        "screenshot": {
            "save_dir": line(
                shot.get("save_dir"), shot_defaults["save_dir"], 400
            ),
            "edit": bool(shot.get("edit", shot_defaults["edit"])),
            "notify": bool(shot.get("notify", shot_defaults["notify"])),
            "clipboard": bool(shot.get("clipboard", shot_defaults["clipboard"])),
            "delay": clamp_int(shot.get("delay"), 0, 60, shot_defaults["delay"]),
            "format": (
                shot_format
                if shot_format in SCREENSHOT_FORMATS
                else shot_defaults["format"]
            ),
            "grim_cmd": line(shot.get("grim_cmd"), shot_defaults["grim_cmd"]),
            "region_cmd": line(
                shot.get("region_cmd"), shot_defaults["region_cmd"]
            ),
            "freeze_cmd": line(
                shot.get("freeze_cmd"), shot_defaults["freeze_cmd"]
            ),
            "window_info_cmd": line(
                shot.get("window_info_cmd"), shot_defaults["window_info_cmd"]
            ),
            "editor_cmd": line(
                shot.get("editor_cmd"), shot_defaults["editor_cmd"]
            ),
            "editor_writes_output": bool(
                shot.get(
                    "editor_writes_output", shot_defaults["editor_writes_output"]
                )
            ),
            "clipboard_copy_cmd": line(
                shot.get("clipboard_copy_cmd"),
                shot_defaults["clipboard_copy_cmd"],
            ),
            "clipboard_paste_once_flag": line(
                shot.get("clipboard_paste_once_flag"),
                shot_defaults["clipboard_paste_once_flag"],
                100,
            ),
            "notify_cmd": line(
                shot.get("notify_cmd"), shot_defaults["notify_cmd"]
            ),
            "imagemagick_cmd": line(
                shot.get("imagemagick_cmd"), shot_defaults["imagemagick_cmd"]
            ),
        },
        "notify": {
            "dedupe_window": round(
                clamp_float(
                    notify.get("dedupe_window"),
                    0.0,
                    60.0,
                    notify_defaults["dedupe_window"],
                ),
                1,
            ),
            "default_urgency": (
                urgency
                if urgency in NOTIFY_URGENCIES
                else notify_defaults["default_urgency"]
            ),
            "default_app_name": line(
                notify.get("default_app_name"),
                notify_defaults["default_app_name"],
                120,
            ),
            "default_icon": line(
                notify.get("default_icon"), notify_defaults["default_icon"], 200
            ),
        },
        "record": {
            "save_dir": line(record.get("save_dir"), "", 400),
            "container": (
                container
                if container in RECORD_CONTAINERS
                else record_defaults["container"]
            ),
            "codec": (
                codec if codec in RECORD_CODECS else record_defaults["codec"]
            ),
            "preset": (
                preset if preset in RECORD_PRESETS else record_defaults["preset"]
            ),
            "crf": clamp_int(record.get("crf"), 0, 51, record_defaults["crf"]),
            "fps": clamp_int(record.get("fps"), 0, 240, record_defaults["fps"]),
            "pixel_format": (
                pixel_format
                if pixel_format in RECORD_PIXEL_FORMATS
                else record_defaults["pixel_format"]
            ),
            "audio": bool(record.get("audio", record_defaults["audio"])),
            "audio_source": line(record.get("audio_source"), "", 200),
        },
        "bin": {
            "scripts_dir": line(
                scripts.get("scripts_dir"), bin_defaults["scripts_dir"], 400
            ),
            "editor": line(scripts.get("editor"), "", 300),
            "shebang": line(
                scripts.get("shebang"), bin_defaults["shebang"], 200
            ),
        },
        "desktop": {
            "applications_dir": line(
                desktop.get("applications_dir"),
                desktop_defaults["applications_dir"],
                400,
            ),
            "editor": line(desktop.get("editor"), "", 300),
            "categories": line(
                desktop.get("categories"), desktop_defaults["categories"], 200
            ),
            "terminal": bool(
                desktop.get("terminal", desktop_defaults["terminal"])
            ),
        },
    }


def sanitize(settings: dict) -> dict:
    clean = {"version": 4}

    colors = settings.get("colors") or {}
    clean["colors"] = {
        key: color(colors.get(key), DEFAULTS["colors"][key]) for key in DEFAULTS["colors"]
    }

    raw_bar = settings.get("bar") or {}
    clean["bar"] = {
        "runtime": (
            raw_bar.get("runtime")
            if isinstance(raw_bar, dict)
            and raw_bar.get("runtime") in ("eww", "gtk")
            else "eww"
        )
    }

    raw = settings.get("appearance") or {}
    clean["appearance"] = {
        "height": clamp_int(raw.get("height"), 16, 80, 28),
        "margin": clamp_int(raw.get("margin"), 0, 40, 5),
        "margin_bottom": clamp_int(raw.get("margin_bottom"), 0, 40, 0),
        "padding": clamp_int(raw.get("padding"), 0, 20, 2),
        "opacity": round(clamp_float(raw.get("opacity"), 0.0, 1.0, 0.8), 2),
        "radius_scale": round(clamp_float(raw.get("radius_scale"), 0.2, 3.0, 1.0), 2),
        "font_scale": round(clamp_float(raw.get("font_scale"), 0.5, 2.5, 1.0), 2),
        "border_width": clamp_int(raw.get("border_width"), 0, 8, 2),
        "border_alpha": round(clamp_float(raw.get("border_alpha"), 0.0, 1.0, 0.1), 2),
    }

    legacy_modules = (
        settings.get("modules") if isinstance(settings.get("modules"), dict) else {}
    )

    monitors = []
    for index, monitor in enumerate(settings.get("monitors") or []):
        if not isinstance(monitor, dict):
            continue
        name = monitor.get("name")
        if not isinstance(name, str) or not name:
            continue
        raw_layout = monitor.get("layout")
        layout = (
            _sanitize_layout(raw_layout, name)
            if isinstance(raw_layout, dict)
            else _layout_from_legacy(name, legacy_modules)
        )
        monitors.append(
            {
                "name": name,
                "id": clamp_int(monitor.get("id"), 0, 64, index),
                "window": str(monitor.get("window") or f"bar_{index}"),
                "layout": layout,
            }
        )
    clean["monitors"] = monitors or json.loads(json.dumps(DEFAULTS["monitors"]))
    clean["modules"] = _modules_from_layouts(clean["monitors"])
    clean["dock"] = _sanitize_dock(settings.get("dock") or {})

    raw_mango = settings.get("mango") or {}
    raw_mango_colors = raw_mango.get("colors") or {}
    clean["mango"] = {
        "border_width": clamp_int(raw_mango.get("border_width"), 0, 20, 4),
        "border_radius": clamp_int(raw_mango.get("border_radius"), 0, 40, 5),
        "gaps_inner": clamp_int(raw_mango.get("gaps_inner"), 0, 40, 5),
        "gaps_outer": clamp_int(raw_mango.get("gaps_outer"), 0, 80, 5),
        "focused_opacity": round(
            clamp_float(raw_mango.get("focused_opacity"), 0.0, 1.0, 1.0), 2
        ),
        "unfocused_opacity": round(
            clamp_float(raw_mango.get("unfocused_opacity"), 0.0, 1.0, 1.0), 2
        ),
        "blur": bool(raw_mango.get("blur", True)),
        "shadow": bool(raw_mango.get("shadow", True)),
        "colors": {
            key: color(raw_mango_colors.get(key), DEFAULTS["mango"]["colors"][key])
            for key in MANGO_COLOR_KEYS
        },
    }

    raw_apps = settings.get("apps") or {}
    raw_kitty = raw_apps.get("kitty") or {}
    raw_fuzzel = raw_apps.get("fuzzel") or {}
    raw_strata = raw_apps.get("strata") or {}
    raw_gtk = raw_apps.get("gtk") or {}
    raw_nvim = raw_apps.get("nvim") or {}
    raw_kvantum = raw_apps.get("kvantum") or {}
    raw_floorp = raw_apps.get("floorp") or {}
    clean["apps"] = {
        "kvantum": {
            "enabled": bool(raw_kvantum.get("enabled", True)),
        },
        "kitty": {
            "opacity": round(clamp_float(raw_kitty.get("opacity"), 0.0, 1.0, 0.9), 2),
            "font_family": text(
                raw_kitty.get("font_family"), DEFAULTS["apps"]["kitty"]["font_family"], 80
            ),
            "font_size": round(clamp_float(raw_kitty.get("font_size"), 6.0, 40.0, 11.0), 1),
        },
        "fuzzel": {
            "font": text(raw_fuzzel.get("font"), DEFAULTS["apps"]["fuzzel"]["font"], 100),
            "width": clamp_int(raw_fuzzel.get("width"), 10, 200, 60),
            "lines": clamp_int(raw_fuzzel.get("lines"), 1, 50, 15),
            "border_width": clamp_int(raw_fuzzel.get("border_width"), 0, 10, 2),
            "border_radius": clamp_int(raw_fuzzel.get("border_radius"), 0, 40, 12),
            "icon_theme": text(
                raw_fuzzel.get("icon_theme"), DEFAULTS["apps"]["fuzzel"]["icon_theme"], 80
            ),
        },
        "strata": {
            "enabled": bool(raw_strata.get("enabled", True)),
            "theme": text(raw_strata.get("theme"), "peel", 40),
        },
        "gtk": {
            "enabled": bool(raw_gtk.get("enabled", True)),
            "generate": bool(raw_gtk.get("generate", True)),
            "theme": (
                "Peel-Dark"
                if raw_gtk.get("generate", True)
                else text(raw_gtk.get("theme"), DEFAULTS["apps"]["gtk"]["theme"], 80)
            ),
            "icon_theme": text(
                raw_gtk.get("icon_theme"), DEFAULTS["apps"]["gtk"]["icon_theme"], 80
            ),
            "font": text(raw_gtk.get("font"), DEFAULTS["apps"]["gtk"]["font"], 80),
            "dark": bool(raw_gtk.get("dark", True)),
        },
        "yazi": {
            "enabled": bool((raw_apps.get("yazi") or {}).get("enabled", True)),
        },
        "nvim": {
            "enabled": bool(raw_nvim.get("enabled", True)),
            "transparent": bool(raw_nvim.get("transparent", True)),
        },
        "copyq": {
            "enabled": bool((raw_apps.get("copyq") or {}).get("enabled", True)),
            "accent": (
                (raw_apps.get("copyq") or {}).get("accent")
                if (raw_apps.get("copyq") or {}).get("accent") in ("primary", "secondary")
                else "primary"
            ),
        },
        "floorp": {
            "enabled": bool(raw_floorp.get("enabled", True)),
            "profile": text(raw_floorp.get("profile"), "", 300),
            "accent": (
                raw_floorp.get("accent")
                if raw_floorp.get("accent") in ("primary", "secondary")
                else "primary"
            ),
            "pages": bool(raw_floorp.get("pages", True)),
            "page_ignore": normalize_domains(raw_floorp.get("page_ignore")),
        },
        "swaync": {
            "enabled": bool((raw_apps.get("swaync") or {}).get("enabled", True)),
            "position_x": (
                (raw_apps.get("swaync") or {}).get("position_x")
                if (raw_apps.get("swaync") or {}).get("position_x") in ("left", "right")
                else "right"
            ),
            "position_y": (
                (raw_apps.get("swaync") or {}).get("position_y")
                if (raw_apps.get("swaync") or {}).get("position_y") in ("top", "bottom")
                else "top"
            ),
            "width": clamp_int(
                (raw_apps.get("swaync") or {}).get("width"), 200, 1600, 500
            ),
            "height": clamp_int(
                (raw_apps.get("swaync") or {}).get("height"), 200, 1600, 600
            ),
            "notification_width": clamp_int(
                (raw_apps.get("swaync") or {}).get("notification_width"), 200, 1600, 500
            ),
            "timeout": clamp_int(
                (raw_apps.get("swaync") or {}).get("timeout"), 0, 120, 5
            ),
            "opacity": round(
                clamp_float((raw_apps.get("swaync") or {}).get("opacity"), 0.0, 1.0, 0.9),
                2,
            ),
            "border_radius": clamp_int(
                (raw_apps.get("swaync") or {}).get("border_radius"), 0, 40, 12
            ),
        },
        "gtklock": {
            "enabled": bool((raw_apps.get("gtklock") or {}).get("enabled", True)),
        },
        "sddm": {
            "enabled": bool((raw_apps.get("sddm") or {}).get("enabled", True)),
        },
        "limine": {
            "enabled": bool((raw_apps.get("limine") or {}).get("enabled", True)),
        },
    }

    clean["commands"] = _sanitize_commands(settings.get("commands") or {})

    raw_wallpaper = settings.get("wallpaper") or {}
    scheme = raw_wallpaper.get("scheme")
    mode = raw_wallpaper.get("mode")
    prefer = raw_wallpaper.get("prefer")
    clean["wallpaper"] = {
        "auto_sync": bool(raw_wallpaper.get("auto_sync", False)),
        "scheme": scheme if scheme in SCHEME_TYPES else DEFAULTS["wallpaper"]["scheme"],
        "mode": mode if mode in SCHEME_MODES else DEFAULTS["wallpaper"]["mode"],
        "prefer": prefer if prefer in SCHEME_PREFERS else DEFAULTS["wallpaper"]["prefer"],
        "last_path": text(raw_wallpaper.get("last_path"), "", 400),
        "last_hash": text(raw_wallpaper.get("last_hash"), "", 64),
    }
    return clean
