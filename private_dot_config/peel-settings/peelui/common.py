"""Paths, shared UI constants and small process/colour helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent
GEN_SCRIPT = BASE_DIR / "gen_config.py"
DEFAULT_SETTINGS = BASE_DIR / "settings.json"
PRESETS_DIR = BASE_DIR / "presets"
APP_ID = "dev.ahmed.PeelSettings"
LAUNCHER = Path.home() / ".local/bin/peel-settings"
COLOR_ROWS = [
    ("primary", "Primary", "Accents, popup borders, focus"),
    ("secondary", "Secondary", "Bar border, hover surfaces"),
    ("background", "Background", "Bar and panel background"),
    ("fg", "Foreground", "Main text"),
    ("info", "Info", "Informational badges"),
    ("warning", "Warning", "Warnings and timer"),
    ("error", "Error", "Errors and critical states"),
    ("text_dim", "Dim text", "Muted labels"),
]

EXTRA_COLOR_ROWS = [
    ("green", "Green"),
    ("yellow", "Yellow"),
    ("red", "Red"),
    ("orange", "Orange"),
    ("blue", "Blue"),
    ("bt_blue", "Bluetooth blue"),
]

MODULE_ROWS = [
    ("workspaces", "Workspaces", "Workspace tags"),
    ("clients", "Active clients", "Current window titles"),
    ("keymode", "Key mode", "Mango key mode indicator"),
    ("caps", "Caps lock", "Caps lock indicator"),
    ("timer", "Pomodoro timer", "Inline timer"),
    ("network", "Network", "Throughput on the HDMI bar"),
    ("sys_stats", "System stats", "Whole RAM/CPU/weather group"),
    ("ram", "RAM usage", "Memory percentage"),
    ("cpu", "CPU load", "CPU percentage"),
    ("weather", "Weather", "Outside temperature"),
    ("control_center", "Control center", "Tray and quick settings button"),
    ("clock", "Clock", "Time and calendar popup"),
    ("layout", "Layout indicator", "Active Mango layout"),
    ("kbd", "Keyboard layout", "Current keyboard layout"),
]

MODULE_VARS = {
    "workspaces": "show_workspaces",
    "clients": "show_clients",
    "keymode": "show_keymode",
    "caps": "show_caps",
    "timer": "show_timer",
    "network": "show_network",
    "sys_stats": "show_sys_stats",
    "ram": "show_ram",
    "cpu": "show_cpu",
    "weather": "show_weather",
    "control_center": "show_control_center",
    "clock": "show_clock",
    "layout": "show_layout",
    "kbd": "show_kbd",
}

MANGO_COLOR_ROWS = [
    ("border", "Border", "Unfocused window border"),
    ("focus", "Focus", "Focused window border"),
    ("urgent", "Urgent", "Urgent window"),
    ("drop", "Drop", "Drop target highlight"),
    ("split", "Split", "Split indicator"),
    ("maximized", "Maximized", "Maximized screen"),
    ("scratchpad", "Scratchpad", "Scratchpad window"),
    ("global", "Global", "Global window"),
    ("overlay", "Overlay", "Overlay indicator"),
    ("root", "Root", "Desktop background"),
    ("shadow", "Shadow", "Window shadow"),
]

DIRTY_SECTIONS = ("colors", "appearance", "modules", "monitors", "mango", "apps", "wallpaper")


def rgba_to_hex(rgba: Gdk.RGBA) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        round(rgba.red * 255), round(rgba.green * 255), round(rgba.blue * 255)
    )


def hex_to_rgba(value: str) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    rgba.parse(value)
    return rgba


def run(command: list[str], timeout: float = 20.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def process_running(name: str) -> bool:
    try:
        return run(["pgrep", "-x", name], timeout=4).returncode == 0
    except subprocess.TimeoutExpired:
        return False
