"""Paths, shared UI constants and small process/colour helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from peelgen.modules import MODULE_KEYS, MODULE_SPECS  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent
GEN_SCRIPT = BASE_DIR / "gen_config.py"
DEFAULT_SETTINGS = BASE_DIR / "settings.json"
PRESETS_DIR = BASE_DIR / "presets"
APP_ID = "dev.ahmed.PeelSettings"
APP_ICON_NAME = APP_ID
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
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
    (spec.key, spec.title, spec.subtitle) for spec in MODULE_SPECS.values()
]

MODULE_VARS = {key: f"show_{key}" for key in MODULE_KEYS}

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

DIRTY_SECTIONS = (
    "bar",
    "notifications",
    "launcher",
    "colors",
    "appearance",
    "modules",
    "monitors",
    "mango",
    "displays",
    "apps",
    "commands",
    "droidcam",
    "dock",
    "wallpaper",
)


def register_app_icon() -> None:
    """Make the bundled app icon available to GTK and use it by default."""
    display = Gdk.Display.get_default()
    if display is not None:
        theme = Gtk.IconTheme.get_for_display(display)
        search_path = theme.get_search_path() or []
        icon_root = str(ASSETS_DIR)
        if icon_root not in search_path:
            theme.add_search_path(icon_root)
    Gtk.Window.set_default_icon_name(APP_ICON_NAME)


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
