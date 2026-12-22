"""GTK settings.ini and gsettings application."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import gen_config as gen

from ..common import run


def _update_ini(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = "[Settings]\n"
    if not path.with_name(path.name + ".peel-backup").exists():
        try:
            path.with_name(path.name + ".peel-backup").write_text(text, encoding="utf-8")
        except OSError:
            pass

    lines = text.splitlines()
    seen = set()
    for index, line in enumerate(lines):
        stripped = line.strip()
        for key, value in values.items():
            if stripped.startswith(key + "="):
                lines[index] = f"{key}={value}"
                seen.add(key)
    missing = [f"{key}={value}" for key, value in values.items() if key not in seen]
    if missing:
        if not any(line.strip() == "[Settings]" for line in lines):
            lines.insert(0, "[Settings]")
        lines.extend(missing)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


GNOME_ACCENTS = {
    "blue": "#3584e4",
    "teal": "#2190a4",
    "green": "#3a944a",
    "yellow": "#c88800",
    "orange": "#ed5b00",
    "red": "#e62d42",
    "pink": "#d56199",
    "purple": "#9141ac",
    "slate": "#6f8396",
}


def nearest_gnome_accent(primary: str) -> str:
    """Pick the gsettings accent-color enum closest to the palette primary."""
    hue, saturation, lightness = gen.hex_to_hsl(primary)
    best_name = "blue"
    best_score = float("inf")
    for name, reference in GNOME_ACCENTS.items():
        ref_hue, ref_sat, ref_light = gen.hex_to_hsl(reference)
        hue_diff = abs(((hue - ref_hue + 180.0) % 360.0) - 180.0)
        score = (
            (hue_diff / 180.0) * saturation
            + abs(saturation - ref_sat) * 0.35
            + abs(lightness - ref_light) * 0.10
        )
        if score < best_score:
            best_score = score
            best_name = name
    return best_name


def apply_gtk(settings: dict) -> None:
    gtk = settings["apps"]["gtk"]
    values = {
        "gtk-theme-name": gtk["theme"],
        "gtk-icon-theme-name": gtk["icon_theme"],
        "gtk-font-name": gtk["font"],
        "gtk-application-prefer-dark-theme": "1" if gtk["dark"] else "0",
    }
    for version in ("gtk-3.0", "gtk-4.0"):
        _update_ini(Path.home() / ".config" / version / "settings.ini", values)

    gsettings = shutil.which("gsettings")
    if not gsettings:
        return
    commands = [
        ("gtk-theme", gtk["theme"]),
        ("icon-theme", gtk["icon_theme"]),
        ("font-name", gtk["font"]),
        ("color-scheme", "prefer-dark" if gtk["dark"] else "default"),
        ("accent-color", nearest_gnome_accent(settings["colors"]["primary"])),
    ]
    for key, value in commands:
        try:
            run([gsettings, "set", "org.gnome.desktop.interface", key, value], timeout=6)
        except subprocess.TimeoutExpired:
            pass
