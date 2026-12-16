#!/usr/bin/env python3
"""Wallpaper palette helpers for Peel Settings.

Reads Variety's current wallpaper, asks matugen for a Material colour scheme
and maps the result onto Peel's shared palette. Also installs the optional
systemd user path unit that keeps the palette in sync when Variety rotates the
wallpaper.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from peelgen.common import (
    ensure_contrast,
    hex_to_hsl,
    hsl_to_hex,
    relative_luminance,
    shortest_hue_delta,
)

VARIETY_WALLPAPER = Path.home() / ".config/variety/wallpaper/wallpaper.jpg.txt"
VARIETY_FALLBACK = Path.home() / ".config/variety/wallpaper/wallpaper.jpg"
UNIT_DIR = Path.home() / ".config/systemd/user"
PATH_UNIT = "peel-wallpaper.path"
SERVICE_UNIT = "peel-wallpaper.service"

PALETTE_KEYS = [
    "primary",
    "secondary",
    "background",
    "fg",
    "info",
    "warning",
    "error",
    "text_dim",
    "green",
    "yellow",
    "red",
    "orange",
    "blue",
    "bt_blue",
]

# Material schemes only provide three accent hues (plus error). These anchors
# fill the semantic slots so terminals and syntax highlighting get recognisable,
# distinct colours while borrowing the wallpaper's saturation and a small hue
# tint. Without them matugen's low-chroma base16 red/green/yellow collapse into
# near-background greys and become unreadable.
SEMANTIC_HUES = {
    "red": 5.0,
    "orange": 25.0,
    "warning": 45.0,
    "yellow": 65.0,
    "green": 145.0,
    "info": 185.0,
    "bt_blue": 210.0,
    "blue": 240.0,
}

# Which palette role drives each Mango colour.
MANGO_FROM_PALETTE = {
    "border": "text_dim",
    "focus": "primary",
    "urgent": "error",
    "drop": "secondary",
    "split": "warning",
    "maximized": "secondary",
    "scratchpad": "info",
    "global": "primary",
    "overlay": "green",
    "root": "background",
    "shadow": "primary",
}


def run(command: list[str], timeout: float = 60.0) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout)


def read_variety_wallpaper() -> Path | None:
    try:
        value = VARIETY_WALLPAPER.read_text(encoding="utf-8").strip()
    except OSError:
        value = ""
    candidates = [Path(value)] if value else []
    candidates.append(VARIETY_FALLBACK)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _color(entry) -> str | None:
    if isinstance(entry, dict):
        for key in ("default", "dark", "light"):
            value = entry.get(key)
            if isinstance(value, dict) and isinstance(value.get("color"), str):
                return value["color"]
    return None


def _semantic_palette(
    background: str,
    primary: str,
    secondary: str,
    tertiary: str,
    error: str,
    source: str,
) -> dict[str, str]:
    """Build readable, distinct semantic colours tinted by the wallpaper."""
    accents = [primary, secondary, tertiary, error]
    saturations = sorted(hex_to_hsl(value)[1] for value in accents)
    saturation = max(0.42, min(0.72, saturations[len(saturations) // 2]))
    source_hue = hex_to_hsl(source)[0]
    lightness = 0.66 if relative_luminance(background) < 0.5 else 0.38
    palette = {}
    for key, anchor in SEMANTIC_HUES.items():
        tint = max(-6.0, min(6.0, shortest_hue_delta(anchor, source_hue) * 0.06))
        value = hsl_to_hex(anchor + tint, saturation, lightness)
        palette[key] = ensure_contrast(value, background, 5.5)
    return palette


def matugen_palette(
    image: Path,
    scheme: str = "scheme-tonal-spot",
    mode: str = "dark",
    prefer: str = "saturation",
) -> dict[str, str]:
    matugen = shutil.which("matugen")
    if not matugen:
        raise RuntimeError("matugen was not found on PATH")
    result = run(
        [
            matugen,
            "image",
            str(image),
            "--json",
            "hex",
            "--dry-run",
            "--mode",
            mode,
            "--type",
            scheme,
            "--prefer",
            prefer,
        ],
        timeout=90,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(detail[-1] if detail else "matugen failed")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"matugen returned invalid JSON: {exc}") from exc

    colors = data.get("colors") or {}

    def role(name: str, fallback: str) -> str:
        value = _color(colors.get(name))
        if value:
            return value
        return fallback

    background = role("background", "#161925")
    foreground = ensure_contrast(role("on_background", "#b8b6b4"), background, 7.0)
    primary = ensure_contrast(role("primary", "#c50ed2"), background, 3.0)
    tertiary = role("tertiary", "#00e8c6")
    secondary = ensure_contrast(role("secondary", tertiary), background, 3.0)
    error = ensure_contrast(role("error", "#e6133e"), background, 4.5)
    source = role("source_color", primary)
    semantic = _semantic_palette(
        background, primary, secondary, tertiary, error, source
    )
    palette = {
        "primary": primary,
        "secondary": secondary,
        "background": background,
        "fg": foreground,
        "info": semantic["info"],
        "warning": semantic["warning"],
        "error": error,
        "text_dim": ensure_contrast(role("outline", "#6d707b"), background, 4.5),
        "green": semantic["green"],
        "yellow": semantic["yellow"],
        "red": semantic["red"],
        "orange": semantic["orange"],
        "blue": semantic["blue"],
        "bt_blue": semantic["bt_blue"],
    }
    # Keep only valid six-digit hex values.
    result_palette = {}
    for key in PALETTE_KEYS:
        value = palette.get(key)
        if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
            result_palette[key] = value.lower()
    if len(result_palette) != len(PALETTE_KEYS):
        raise RuntimeError("matugen did not return a complete palette")
    return result_palette


def apply_palette(settings: dict, palette: dict[str, str]) -> dict:
    """Return settings with the shared palette and dependent Mango colours set."""
    settings = json.loads(json.dumps(settings))
    settings["colors"] = dict(palette)
    mango = settings.setdefault("mango", {})
    mango_colors = mango.setdefault("colors", {})
    for key, role in MANGO_FROM_PALETTE.items():
        mango_colors[key] = palette[role]
    return settings


def units_installed() -> bool:
    if not (UNIT_DIR / PATH_UNIT).exists():
        return False
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return False
    result = run([systemctl, "--user", "is-enabled", PATH_UNIT], timeout=10)
    return result.returncode == 0


def _write_unit(name: str, content: str) -> None:
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    (UNIT_DIR / name).write_text(content, encoding="utf-8")


def install_units(launcher: Path) -> None:
    _write_unit(
        SERVICE_UNIT,
        "\n".join(
            [
                "[Unit]",
                "Description=Apply Variety wallpaper colours to Peel Settings",
                "",
                "[Service]",
                "Type=oneshot",
                "KillMode=process",
                "TimeoutStartSec=180",
                f"ExecStart=%h/.local/bin/peel-settings --sync-wallpaper",
                "",
            ]
        ),
    )
    _write_unit(
        PATH_UNIT,
        "\n".join(
            [
                "[Unit]",
                "Description=Watch Variety wallpaper changes for Peel Settings",
                "",
                "[Path]",
                "PathChanged=%h/.config/variety/wallpaper/wallpaper.jpg.txt",
                f"Unit={SERVICE_UNIT}",
                "",
                "[Install]",
                "WantedBy=default.target",
                "",
            ]
        ),
    )
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return
    run([systemctl, "--user", "daemon-reload"], timeout=15)
    run([systemctl, "--user", "enable", "--now", PATH_UNIT], timeout=15)


def remove_units() -> None:
    systemctl = shutil.which("systemctl")
    if systemctl:
        run([systemctl, "--user", "disable", "--now", PATH_UNIT], timeout=15)
        run([systemctl, "--user", "daemon-reload"], timeout=15)
    for name in (PATH_UNIT, SERVICE_UNIT):
        try:
            (UNIT_DIR / name).unlink()
        except FileNotFoundError:
            pass
