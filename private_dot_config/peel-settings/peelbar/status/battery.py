"""Battery, power-profile and SwayNC notification probes."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from .common import run_command
from .constants import (
    BATTERY_LABELS,
    CHARGE_ICONS,
    DISCHARGE_ICONS,
    PROFILE_ICONS,
    PROFILES,
)


def _read_text(path: Path, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return default


def _read_int(path: Path, default: int = 0) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return default


def _pick_icon(icons: tuple[tuple[int, str], ...], capacity: int) -> str:
    for limit, glyph in icons:
        if capacity <= limit:
            return glyph
    return icons[-1][1]


def read_battery(root: Path | str | None = None) -> dict:
    supply_root = Path(root) if root is not None else Path("/sys/class/power_supply")
    try:
        supplies = list(supply_root.iterdir())
    except OSError:
        supplies = []
    batteries = []
    ac_online = False
    for supply in supplies:
        supply_type = _read_text(supply / "type")
        if supply_type == "Battery":
            batteries.append(supply)
        elif supply_type == "Mains":
            ac_online = ac_online or _read_int(supply / "online") == 1
    if not batteries:
        return {
            "capacity": 0,
            "status": "Unknown",
            "connected": False,
            "state": "unknown",
            "icon": "󰂑",
            "label": "No battery",
        }
    capacity = round(
        sum(_read_int(battery / "capacity") for battery in batteries)
        / len(batteries)
    )
    status = _read_text(batteries[0] / "status", "Unknown") or "Unknown"
    connected = ac_online or status in {"Charging", "Full", "Not charging"}
    if status == "Charging":
        state = "charging"
    elif status == "Full":
        state = "full"
    elif status == "Not charging":
        state = "connected"
    elif status == "Discharging":
        state = "critical" if capacity <= 15 else ("low" if capacity <= 30 else "discharging")
    elif connected:
        state = "connected"
    else:
        state = "unknown"
    if state in {"charging", "full", "connected"}:
        icon = _pick_icon(CHARGE_ICONS, capacity)
    elif state == "critical":
        icon = "󰂃"
    elif state == "unknown":
        icon = "󰂑"
    else:
        icon = _pick_icon(DISCHARGE_ICONS, capacity)
    return {
        "capacity": capacity,
        "status": status,
        "connected": connected,
        "state": state,
        "icon": icon,
        "label": BATTERY_LABELS[state],
    }


def read_power_profile() -> dict:
    active = "balanced"
    if shutil.which("powerprofilesctl") is not None:
        text = run_command(["powerprofilesctl", "get"], timeout=1.0).strip()
        if text in PROFILE_ICONS:
            active = text
    return {
        "active": active,
        "icon": PROFILE_ICONS.get(active, "󰾅"),
        "profiles": [dict(item) for item in PROFILES],
    }


def read_swaync() -> dict:
    if shutil.which("swaync-client") is None:
        return {
            "icon": "",
            "count": 0,
            "dnd": False,
            "tooltip": "swaync-client missing",
        }
    dnd_text = run_command(["swaync-client", "-D", "-sw"], timeout=1.0).strip().lower()
    count_text = run_command(["swaync-client", "-c", "-sw"], timeout=1.0).strip()
    match = re.search(r"\d+", count_text)
    count = int(match.group()) if match else 0
    dnd = dnd_text == "true" or dnd_text.startswith("true")
    tooltip = "Do Not Disturb" if dnd else f"{count} unread"
    return {
        "icon": "" if dnd else "",
        "count": count,
        "dnd": dnd,
        "tooltip": tooltip,
    }
