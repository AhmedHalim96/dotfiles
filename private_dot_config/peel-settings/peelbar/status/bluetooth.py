"""Bluetooth / BlueZ status probes."""

from __future__ import annotations

import re
import shutil

from .common import run_command


BT_ICON_MAP = (
    (r"audio-headset|audio-headphones|headphone|headset", "󰋋"),
    (r"input-gamepad|controller|gamepad", "󰊴"),
    (r"phone", "󰄜"),
    (r"input-mouse|mouse", "󰍽"),
)


def _empty_bluetooth(enabled: bool = False) -> dict:
    return {
        "enabled": enabled,
        "connected": False,
        "discovering": False,
        "icon": "󰂲",
        "connected_name": "Disabled" if not enabled else "Disconnected",
        "connected_battery": "",
        "devices": [],
    }


def parse_bluetooth_show(text: str) -> dict:
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        values[key.strip()] = value.strip()
    return values


def parse_bluetooth_devices(text: str) -> list[dict]:
    devices = []
    for line in text.splitlines():
        parts = line.strip().split(maxsplit=2)
        if len(parts) < 2 or parts[0] != "Device":
            continue
        name = parts[2].strip() if len(parts) > 2 else parts[1]
        devices.append({"mac": parts[1], "name": name or parts[1]})
    return devices


def parse_bluetooth_info(text: str) -> dict:
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        values.setdefault(key.strip(), value.strip())
    battery = ""
    match = re.search(r"\((\d+)\)", values.get("Battery Percentage", ""))
    if match:
        battery = f"{match.group(1)}%"
    return {
        "name": values.get("Alias") or values.get("Name") or "Unknown",
        "icon_raw": values.get("Icon", ""),
        "trusted": values.get("Trusted", "").lower() == "yes",
        "connected": values.get("Connected", "").lower() == "yes",
        "battery": battery,
    }


def bluetooth_device_icon(icon_raw: str, name: str) -> str:
    combined = f"{name} {icon_raw}"
    for pattern, glyph in BT_ICON_MAP:
        if re.search(pattern, combined, re.IGNORECASE):
            return glyph
    return "󰂱"


def read_bluetooth(detailed: bool = False) -> dict:
    if shutil.which("bluetoothctl") is None:
        return _empty_bluetooth(False)
    adapter = parse_bluetooth_show(run_command(["bluetoothctl", "show"], timeout=1.2))
    if not adapter:
        return _empty_bluetooth(False)
    enabled = adapter.get("Powered", "").lower() == "yes"
    if not enabled:
        return _empty_bluetooth(False)
    connected_raw = parse_bluetooth_devices(
        run_command(["bluetoothctl", "devices", "Connected"], timeout=1.2)
    )
    state = _empty_bluetooth(True)
    state["discovering"] = adapter.get("Discovering", "").lower() == "yes"
    if not detailed:
        state["connected"] = bool(connected_raw)
        state["icon"] = "󰂱" if connected_raw else "󰂯"
        if connected_raw:
            state["connected_name"] = connected_raw[0]["name"]
        return state

    paired_raw = parse_bluetooth_devices(
        run_command(["bluetoothctl", "devices", "Paired"], timeout=1.2)
    )
    merged: dict[str, str] = {}
    for entry in paired_raw + connected_raw:
        merged.setdefault(entry["mac"], entry["name"])
    devices = []
    primary_name = ""
    primary_battery = ""
    for mac, fallback_name in merged.items():
        info = parse_bluetooth_info(
            run_command(["bluetoothctl", "info", mac], timeout=1.0)
        )
        name = info["name"] if info["name"] != "Unknown" else fallback_name
        item = {
            "name": name,
            "mac": mac,
            "connected": info["connected"]
            or any(entry["mac"] == mac for entry in connected_raw),
            "trusted": info["trusted"],
            "icon": bluetooth_device_icon(info["icon_raw"], name),
            "battery": info["battery"],
        }
        if item["connected"] and not primary_name:
            primary_name = name
            primary_battery = item["battery"]
        devices.append(item)
    devices.sort(key=lambda item: (not item["connected"], item["name"].lower()))
    state["devices"] = devices
    state["connected"] = any(item["connected"] for item in devices)
    state["icon"] = "󰂱" if state["connected"] else "󰂯"
    if primary_name:
        state["connected_name"] = primary_name
        state["connected_battery"] = primary_battery
    return state
