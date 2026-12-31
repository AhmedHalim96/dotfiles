"""Settings sanitizing and loading for Peel settings."""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..common import (
    clamp_float,
    clamp_int,
    color,
    deep_merge,
    normalize_domains,
    text,
)
from ..modules import MODULE_KEYS, SLOTS, default_layout
from .defaults import (
    DEFAULT_COMMANDS,
    DEFAULT_DOCK_ITEMS,
    DEFAULT_DROIDCAM,
    DEFAULT_LAUNCHER,
    DEFAULTS,
    MANGO_COLOR_KEYS,
    NOTIFY_URGENCIES,
    RECORD_CODECS,
    RECORD_CONTAINERS,
    RECORD_PIXEL_FORMATS,
    RECORD_PRESETS,
    record_codec_for_container,
    SCHEME_MODES,
    SCHEME_PREFERS,
    SCHEME_TYPES,
    SCREENSHOT_FORMATS,
)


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


_MANGO_MOD_ALIASES = {
    "NONE": "NONE",
    "SUPER": "SUPER",
    "SHIFT": "SHIFT",
    "CTRL": "CTRL",
    "CONTROL": "CTRL",
    "ALT": "ALT",
}
_MANGO_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _normalize_mango_mods(value) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return "NONE"
    parts = [part.strip() for part in raw.split("+") if part.strip()]
    if not parts:
        return None
    mods: list[str] = []
    for part in parts:
        canonical = _MANGO_MOD_ALIASES.get(part.upper())
        if canonical is None:
            return None
        if canonical == "NONE":
            if len(parts) > 1:
                return None
            continue
        if canonical not in mods:
            mods.append(canonical)
    return "+".join(mods) if mods else "NONE"


def normalize_mango_binding(raw) -> dict | None:
    """Validate and normalize one custom Mango ``bind=`` entry."""
    if not isinstance(raw, dict):
        return None
    mode = text(raw.get("mode"), "default", 40) or "default"
    if not _MANGO_TOKEN_RE.match(mode):
        return None
    mods = _normalize_mango_mods(raw.get("mods"))
    if mods is None:
        return None
    key = text(raw.get("key"), "", 80)
    action = text(raw.get("action"), "", 80)
    args = text(raw.get("args"), "", 500)
    label = text(raw.get("label"), "", 80)
    if (
        not key
        or not action
        or not _MANGO_TOKEN_RE.match(key)
        or not _MANGO_TOKEN_RE.match(action)
        or any(char in key + action for char in ",=\n\r\t ")
        or any(char in args for char in "\n\r")
        or any(char in mode for char in "\n\r\t ")
    ):
        return None
    label = " ".join(label.replace("\r", " ").replace("\n", " ").split())
    return {
        "mode": mode,
        "mods": mods,
        "key": key,
        "action": action,
        "args": args,
        "label": label,
    }


def _sanitize_mango_keybindings(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    bindings: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for entry in raw[:128]:
        binding = normalize_mango_binding(entry)
        if binding is None:
            continue
        shortcut = (binding["mode"], binding["mods"], binding["key"])
        if shortcut in seen:
            continue
        seen.add(shortcut)
        bindings.append(binding)
    return bindings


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
        "show_previews": bool(raw.get("show_previews", True)),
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
    container = (
        record.get("container")
        if record.get("container") in RECORD_CONTAINERS
        else record_defaults["container"]
    )
    codec = (
        record.get("codec")
        if record.get("codec") in RECORD_CODECS
        else record_defaults["codec"]
    )
    codec = record_codec_for_container(container, codec)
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
            "container": container,
            "codec": codec,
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


def _sanitize_displays(raw) -> list[dict]:
    """Validate Mango monitor_rule entries while preserving their order."""
    if not isinstance(raw, list):
        return []
    cleaned: list[dict] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = text(entry.get("name"), "", 80)
        if (
            not name
            or name in seen
            or any(char in name for char in ",\n\r")
        ):
            continue
        seen.add(name)
        refresh = round(clamp_float(entry.get("refresh"), 0.001, 1000.0, 60.0), 3)
        cleaned.append(
            {
                "name": name,
                "enabled": bool(entry.get("enabled", True)),
                "width": clamp_int(entry.get("width"), 1, 9999, 1920),
                "height": clamp_int(entry.get("height"), 1, 9999, 1080),
                "refresh": refresh,
                "x": clamp_int(entry.get("x"), 0, 99999, 0),
                "y": clamp_int(entry.get("y"), 0, 99999, 0),
                "scale": round(
                    clamp_float(entry.get("scale"), 0.5, 4.0, 1.0), 2
                ),
                "rr": clamp_int(entry.get("rr"), 0, 7, 0),
                "vrr": bool(entry.get("vrr", False)),
                "primary": bool(entry.get("primary", False)),
            }
        )
        if len(cleaned) >= 16:
            break
    return cleaned


def _sanitize_droidcam(raw: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    defaults = DEFAULT_DROIDCAM
    mode = text(raw.get("mode"), defaults["mode"], 20).strip()
    if mode not in ("wifi", "adb"):
        mode = defaults["mode"]
    ip = text(raw.get("ip"), defaults["ip"], 255).strip()
    if any(ch.isspace() or ord(ch) < 32 for ch in ip):
        ip = ""
    port = clamp_int(raw.get("port"), 1, 65535, defaults["port"])
    size = text(raw.get("size"), defaults["size"], 32).strip()
    if not re.match(r"^[1-9][0-9]{1,4}x[1-9][0-9]{1,4}$", size):
        size = defaults["size"]
    device = text(raw.get("device"), defaults["device"], 64).strip()
    if not re.match(r"^/dev/video[0-9]+$", device):
        device = defaults["device"]
    record_dir = text(
        raw.get("record_dir"), defaults["record_dir"], 400
    ).strip()
    if not record_dir:
        record_dir = defaults["record_dir"]
    try:
        rotation = int(raw.get("rotation", defaults["rotation"]))
    except (TypeError, ValueError):
        rotation = defaults["rotation"]
    if rotation not in (0, 90, 180, 270):
        rotation = defaults["rotation"]
    return {
        "mode": mode,
        "ip": ip,
        "port": port,
        "size": size,
        "device": device,
        "record_dir": record_dir,
        "rotation": rotation,
        "listen_preview": bool(
            raw.get("listen_preview", defaults["listen_preview"])
        ),
        "listen_record": bool(
            raw.get("listen_record", defaults["listen_record"])
        ),
    }


def sanitize(settings: dict) -> dict:
    clean = {"version": 4}

    colors = settings.get("colors") or {}
    clean["colors"] = {
        key: color(colors.get(key), DEFAULTS["colors"][key]) for key in DEFAULTS["colors"]
    }

    raw_notifications = settings.get("notifications") or {}
    clean["notifications"] = {
        "backend": (
            raw_notifications.get("backend")
            if isinstance(raw_notifications, dict)
            and raw_notifications.get("backend") in ("gtk", "swaync")
            else "gtk"
        )
    }

    raw_launcher = settings.get("launcher") or {}
    if not isinstance(raw_launcher, dict):
        raw_launcher = {}
    anchor_values = (
        "top-left",
        "top",
        "top-right",
        "left",
        "center",
        "right",
        "bottom-left",
        "bottom",
        "bottom-right",
    )
    anchor = (
        raw_launcher.get("anchor")
        if raw_launcher.get("anchor") in anchor_values
        else DEFAULT_LAUNCHER["anchor"]
    )
    x_margin = clamp_int(
        raw_launcher.get("x_margin"),
        0,
        2000,
        DEFAULT_LAUNCHER["x_margin"],
    )
    y_margin = clamp_int(
        raw_launcher.get("y_margin"),
        0,
        4000,
        DEFAULT_LAUNCHER["y_margin"],
    )
    monitor_positions: dict[str, dict] = {}
    raw_positions = raw_launcher.get("monitor_positions")
    if isinstance(raw_positions, dict):
        for name, value in raw_positions.items():
            if len(monitor_positions) >= 32:
                break
            if not isinstance(name, str) or not name.strip():
                continue
            if not isinstance(value, dict):
                continue
            monitor_positions[name.strip()] = {
                "anchor": (
                    value.get("anchor")
                    if value.get("anchor") in anchor_values
                    else anchor
                ),
                "x_margin": clamp_int(
                    value.get("x_margin"), 0, 2000, x_margin
                ),
                "y_margin": clamp_int(
                    value.get("y_margin"), 0, 4000, y_margin
                ),
            }
    clean["launcher"] = {
        "backend": (
            raw_launcher.get("backend")
            if raw_launcher.get("backend") in ("fuzzel", "peel")
            else DEFAULT_LAUNCHER["backend"]
        ),
        "width": clamp_int(
            raw_launcher.get("width"), 300, 1400, DEFAULT_LAUNCHER["width"]
        ),
        "lines": clamp_int(
            raw_launcher.get("lines"), 1, 50, DEFAULT_LAUNCHER["lines"]
        ),
        "dmenu_lines": clamp_int(
            raw_launcher.get("dmenu_lines"),
            1,
            50,
            DEFAULT_LAUNCHER["dmenu_lines"],
        ),
        "font": text(
            raw_launcher.get("font"), DEFAULT_LAUNCHER["font"], 120
        ),
        "icon_theme": text(
            raw_launcher.get("icon_theme"),
            DEFAULT_LAUNCHER["icon_theme"],
            80,
        ),
        "icon_size": clamp_int(
            raw_launcher.get("icon_size"),
            16,
            64,
            DEFAULT_LAUNCHER["icon_size"],
        ),
        "icon_position": (
            raw_launcher.get("icon_position")
            if raw_launcher.get("icon_position")
            in ("left", "right", "hidden")
            else DEFAULT_LAUNCHER["icon_position"]
        ),
        "border_width": clamp_int(
            raw_launcher.get("border_width"),
            0,
            10,
            DEFAULT_LAUNCHER["border_width"],
        ),
        "border_radius": clamp_int(
            raw_launcher.get("border_radius"),
            0,
            40,
            DEFAULT_LAUNCHER["border_radius"],
        ),
        "opacity": round(
            clamp_float(
                raw_launcher.get("opacity"),
                0.1,
                1.0,
                DEFAULT_LAUNCHER["opacity"],
            ),
            2,
        ),
        "anchor": anchor,
        "x_margin": x_margin,
        "y_margin": y_margin,
        "monitor_positions": monitor_positions,
        "settings_search": bool(
            raw_launcher.get(
                "settings_search", DEFAULT_LAUNCHER["settings_search"]
            )
        ),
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
    clean["displays"] = _sanitize_displays(settings.get("displays"))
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
        "keybindings": _sanitize_mango_keybindings(
            raw_mango.get("keybindings")
        ),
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
    raw_zed = raw_apps.get("zed") or {}
    raw_starship = raw_apps.get("starship") or {}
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
        "zed": {
            "enabled": bool(raw_zed.get("enabled", True)),
        },
        "starship": {
            "enabled": bool(raw_starship.get("enabled", True)),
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
    clean["droidcam"] = _sanitize_droidcam(settings.get("droidcam") or {})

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
