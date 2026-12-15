#!/usr/bin/env python3
import json
import time
from pathlib import Path

POWER_SUPPLY = Path("/sys/class/power_supply")

# Material Design battery glyphs. Each tuple is (upper percentage, icon).
DISCHARGE_ICONS = (
    (10, "󰂃"),   # battery_alert
    (20, "󰁺"),   # battery_10
    (30, "󰁻"),   # battery_20
    (40, "󰁼"),   # battery_30
    (50, "󰁽"),   # battery_40
    (60, "󰁾"),   # battery_50
    (70, "󰁿"),   # battery_60
    (80, "󰂀"),   # battery_70
    (90, "󰂁"),   # battery_80
    (99, "󰂂"),   # battery_90
    (100, "󰁹"),  # battery_full
)

CHARGE_ICONS = (
    (10, "󰢜"),   # battery_charging_10
    (20, "󰂆"),   # battery_charging_20
    (30, "󰂇"),   # battery_charging_30
    (40, "󰂈"),   # battery_charging_40
    (50, "󰢝"),   # battery_charging_50
    (60, "󰂉"),   # battery_charging_60
    (70, "󰢞"),   # battery_charging_70
    (80, "󰂊"),   # battery_charging_80
    (90, "󰂋"),   # battery_charging_90
    (100, "󰂅"),  # battery_charging_100
)

STATE_LABELS = {
    "charging": "Charging",
    "full": "Full",
    "connected": "Plugged in",
    "discharging": "Discharging",
    "low": "Low battery",
    "critical": "Critical battery",
    "unknown": "Unknown",
}


def read_text(path, default=""):
    try:
        return path.read_text().strip()
    except OSError:
        return default


def read_int(path, default=0):
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return default


def pick_icon(icons, capacity):
    for limit, icon in icons:
        if capacity <= limit:
            return icon
    return icons[-1][1]


def get_battery():
    try:
        supplies = list(POWER_SUPPLY.iterdir())
    except OSError:
        supplies = []

    batteries = []
    ac_online = False

    for supply in supplies:
        supply_type = read_text(supply / "type")
        if supply_type == "Battery":
            batteries.append(supply)
        elif supply_type == "Mains":
            ac_online = ac_online or read_int(supply / "online") == 1

    if not batteries:
        return {
            "capacity": 0,
            "status": "Unknown",
            "connected": False,
            "state": "unknown",
            "icon": "󰂑",  # battery_unknown
            "label": "No battery",
        }

    capacity = round(sum(read_int(battery / "capacity") for battery in batteries) / len(batteries))
    status = read_text(batteries[0] / "status", "Unknown") or "Unknown"
    connected = ac_online or status in {"Charging", "Full", "Not charging"}

    # `state` is used directly as a CSS class in widget.yuck/_style.scss.
    if status == "Charging":
        state = "charging"
    elif status == "Full":
        state = "full"
    elif status == "Not charging":
        state = "connected"
    elif status == "Discharging":
        if capacity <= 15:
            state = "critical"
        elif capacity <= 30:
            state = "low"
        else:
            state = "discharging"
    elif connected:
        state = "connected"
    else:
        state = "unknown"

    if state in {"charging", "full", "connected"}:
        icon = pick_icon(CHARGE_ICONS, capacity)
    elif state == "critical":
        icon = "󰂃"  # battery_alert
    elif state == "unknown":
        icon = "󰂑"  # battery_unknown
    else:
        icon = pick_icon(DISCHARGE_ICONS, capacity)

    return {
        "capacity": capacity,
        "status": status,
        "connected": connected,
        "state": state,
        "icon": icon,
        "label": STATE_LABELS[state],
    }


def main():
    last_data = None

    while True:
        data = get_battery()
        if data != last_data:
            print(json.dumps(data), flush=True)
            last_data = data
        time.sleep(2)


if __name__ == "__main__":
    main()
