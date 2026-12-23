"""Static labels, metric thresholds and icon tables for status probes."""

from __future__ import annotations

from pathlib import Path

PROFILE_ICONS = {
    "performance": "󰓅",
    "balanced": "󰾅",
    "power-saver": "󰌪",
}
PROFILES = [
    {"id": "power-saver", "name": "Power Saver", "icon": "󰌪"},
    {"id": "balanced", "name": "Balanced", "icon": "󰾅"},
    {"id": "performance", "name": "Performance", "icon": "󰓅"},
]

PLAYER_ICONS = {
    "spotify": "󰓇",
    "firefox": "󰈹",
    "firefox-esr": "󰈹",
    "librewolf": "󰈹",
    "vlc": "󰕼",
    "mpv": "󰎁",
}
DEFAULT_PLAYER_ICON = "󰎈"
IGNORED_PLAYERS = {"playerctld", "org.mpris.MediaPlayer2.playerctld"}
MPRIS_FORMAT = (
    "{{status}}\x1f{{title}}\x1f{{artist}}\x1f{{album}}\x1f"
    "{{mpris:artUrl}}\x1f{{mpris:length}}\x1f{{position}}\x1f"
    "{{shuffle}}\x1f{{loop}}"
)
ART_CACHE_DIR = (
    Path.home() / ".cache/peel-bar/mpris-art"
)
MAX_ART_BYTES = 5 * 1024 * 1024
ART_FAILURE_TTL = 30.0
_ART_FAILURES: dict[str, float] = {}

DISCHARGE_ICONS = (
    (10, "󰂃"),
    (20, "󰁺"),
    (30, "󰁻"),
    (40, "󰁼"),
    (50, "󰁽"),
    (60, "󰁾"),
    (70, "󰁿"),
    (80, "󰂀"),
    (90, "󰂁"),
    (99, "󰂂"),
    (100, "󰁹"),
)
CHARGE_ICONS = (
    (10, "󰢜"),
    (20, "󰂆"),
    (30, "󰂇"),
    (40, "󰂈"),
    (50, "󰢝"),
    (60, "󰂉"),
    (70, "󰢞"),
    (80, "󰂊"),
    (90, "󰂋"),
    (100, "󰂅"),
)
BATTERY_LABELS = {
    "charging": "Charging",
    "full": "Full",
    "connected": "Plugged in",
    "discharging": "Discharging",
    "low": "Low battery",
    "critical": "Critical battery",
    "unknown": "Unknown",
}

EMPTY_MPRIS = {
    "visible": False,
    "status": "stopped",
    "title": "",
    "artist": "",
    "album": "",
    "art": "",
    "player": "",
    "player_icon": DEFAULT_PLAYER_ICON,
    "shuffle": False,
    "loop": "None",
    "can_seek": False,
    "position": 0.0,
    "length": 0.0,
    "position_text": "0:00",
    "length_text": "0:00",
    "index": 0,
    "count": 0,
    "players": [],
}
