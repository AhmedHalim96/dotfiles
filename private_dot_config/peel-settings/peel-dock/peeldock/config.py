"""Dock configuration defaults, paths and colour helpers."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

CONFIG_PATH = Path(
    os.environ.get("PEEL_DOCK_CONFIG", str(Path.home() / ".config/peel-dock/config.json"))
).expanduser()
THEME_PATH = Path(
    os.environ.get("PEEL_DOCK_THEME", str(Path.home() / ".config/peel-dock/theme.css"))
).expanduser()

DEFAULT_ITEMS = [
    {"type": "app", "id": "floorp.desktop"},
    {"type": "app", "id": "org.gnome.Nautilus.desktop"},
    {"type": "app", "id": "kitty.desktop"},
    {"type": "separator"},
    {"type": "app", "id": "dev.ahmed.PeelSettings.desktop"},
]
DEFAULT_DOCK = {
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
    "items": DEFAULT_ITEMS,
}

FALLBACK_COLORS = {
    "dock_background": "rgba(24, 28, 30, 0.9)",
    "dock_border": "rgba(68, 104, 125, 0.6)",
    "dock_highlight": "rgba(49, 53, 55, 0.6)",
    "dock_hover": "rgba(132, 207, 250, 0.2)",
    "dock_hover_border": "rgba(132, 207, 250, 0.6)",
    "dock_fg": "#e0e3e6",
    "dock_primary": "#84cffa",
    "dock_secondary": "#afcadd",
    "dock_dim": "rgba(137, 146, 152, 0.72)",
    "dock_separator": "rgba(224, 227, 230, 0.22)",
    "dock_indicator": "#84cffa",
    "dock_shadow": "rgba(0, 0, 0, 0.48)",
    "dock_surface": "rgba(32, 36, 38, 0.98)",
    "dock_error": "#e6133e",
}

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
RGBA_RE = re.compile(r"^rgba?\(([^)]+)\)$", re.IGNORECASE)
DEFINE_RE = re.compile(r"@define-color\s+([A-Za-z0-9_-]+)\s+([^;]+);")


def log(message: str) -> None:
    print(f"peel-dock: {message}", file=sys.stderr, flush=True)


def clamp_int(value, low: int, high: int, default: int) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def clamp_float(value, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def normalize_config(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    items_raw = raw.get("items")
    items: list[dict] = []
    if isinstance(items_raw, list):
        seen_apps: set[str] = set()
        for item in items_raw[:64]:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "separator":
                items.append({"type": "separator"})
            elif kind == "app":
                desktop_id = item.get("id")
                if not isinstance(desktop_id, str):
                    continue
                desktop_id = desktop_id.strip()
                if (
                    not desktop_id
                    or "/" in desktop_id
                    or "\\" in desktop_id
                    or "\n" in desktop_id
                    or "\r" in desktop_id
                    or not desktop_id.endswith(".desktop")
                    or desktop_id in seen_apps
                ):
                    continue
                seen_apps.add(desktop_id)
                items.append({"type": "app", "id": desktop_id})
            elif kind == "command":
                command = item.get("command")
                if not isinstance(command, str) or not command.strip():
                    continue
                command = command.strip()
                if "\n" in command or "\r" in command:
                    continue
                items.append(
                    {
                        "type": "command",
                        "name": str(item.get("name") or "Command")[:80],
                        "icon": str(item.get("icon") or "application-x-executable")[:200],
                        "command": command[:500],
                    }
                )
    else:
        items = [dict(item) for item in DEFAULT_ITEMS]
    monitor = raw.get("monitor", "auto")
    if not isinstance(monitor, str) or not monitor.strip() or "\n" in monitor or "\r" in monitor:
        monitor = "auto"
    return {
        "monitor": monitor.strip()[:80],
        "icon_size": clamp_int(raw.get("icon_size"), 24, 96, 48),
        "autohide": bool(raw.get("autohide", True)),
        "reveal_delay": round(
            clamp_float(raw.get("reveal_delay"), 0.0, 5.0, 0.4), 1
        ),
        "hide_delay": round(clamp_float(raw.get("hide_delay"), 0.5, 30.0, 3.0), 1),
        "reveal_zone": clamp_int(raw.get("reveal_zone"), 1, 12, 3),
        "opacity": round(clamp_float(raw.get("opacity"), 0.3, 1.0, 0.88), 2),
        "magnify": bool(raw.get("magnify", True)),
        "magnify_scale": round(clamp_float(raw.get("magnify_scale"), 1.0, 1.8, 1.35), 2),
        "running_dots": bool(raw.get("running_dots", True)),
        "show_clients": bool(raw.get("show_clients", True)),
        "show_previews": bool(raw.get("show_previews", True)),
        "items": items,
    }


def parse_color(value: str, fallback: tuple[float, float, float, float]):
    value = value.strip()
    if HEX_RE.match(value):
        return (
            int(value[1:3], 16) / 255.0,
            int(value[3:5], 16) / 255.0,
            int(value[5:7], 16) / 255.0,
            1.0,
        )
    match = RGBA_RE.match(value)
    if match:
        parts = [part.strip() for part in re.split(r"[,\s]+", match.group(1)) if part.strip()]
        if len(parts) in (3, 4):
            try:
                channels = [float(part) for part in parts[:3]]
                alpha = float(parts[3]) if len(parts) == 4 else 1.0
                if any(channel > 1.0 for channel in channels):
                    channels = [channel / 255.0 for channel in channels]
                return (
                    max(0.0, min(1.0, channels[0])),
                    max(0.0, min(1.0, channels[1])),
                    max(0.0, min(1.0, channels[2])),
                    max(0.0, min(1.0, alpha)),
                )
            except ValueError:
                pass
    return fallback
