"""Wallpaper discovery and the shared image assets for system targets."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .schema import TargetDirs

VARIETY_WALLPAPER = Path.home() / ".config/variety/wallpaper/wallpaper.jpg.txt"
VARIETY_FALLBACK = Path.home() / ".config/variety/wallpaper/wallpaper.jpg"

WALLPAPER_WIDTH = 1920
WALLPAPER_HEIGHT = 1080


def wallpaper_source(settings: dict) -> Path | None:
    """Return the newest known wallpaper, preferring the applied one."""
    candidates: list[Path] = []
    last = (settings.get("wallpaper") or {}).get("last_path") or ""
    if last:
        candidates.append(Path(last).expanduser())
    try:
        value = VARIETY_WALLPAPER.read_text(encoding="utf-8").strip()
    except OSError:
        value = ""
    if value:
        candidates.append(Path(value))
    candidates.append(VARIETY_FALLBACK)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _imagemagick() -> str | None:
    return shutil.which("magick") or shutil.which("convert")


def convert_wallpaper(source: Path, destination: Path) -> bool:
    """Write a 1920x1080 JPEG copy atomically; False when conversion is unavailable."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    magick = _imagemagick()
    if not magick:
        return False

    temp = destination.with_name(f".{destination.stem}.tmp{destination.suffix}")
    command = [
        magick,
        str(source),
        "-auto-orient",
        "-resize",
        f"{WALLPAPER_WIDTH}x{WALLPAPER_HEIGHT}^",
        "-gravity",
        "center",
        "-extent",
        f"{WALLPAPER_WIDTH}x{WALLPAPER_HEIGHT}",
        "-strip",
        "-quality",
        "88",
        str(temp),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=90
        )
        if result.returncode != 0 or not temp.is_file() or temp.stat().st_size == 0:
            return False
        os.replace(temp, destination)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        try:
            temp.unlink()
        except OSError:
            pass


def render_target_wallpapers(settings: dict, dirs: TargetDirs) -> list[Path]:
    """Create the lock, SDDM and Limine wallpaper copies used by the integrations."""
    all_targets = {
        "gtklock": dirs.runtime / "wallpaper/lock.jpg",
        "sddm": dirs.runtime / "system/sddm/background.jpg",
        "limine": dirs.runtime / "system/limine/bg.jpg",
    }
    targets: list[Path] = []
    for key, destination in all_targets.items():
        if settings["apps"][key]["enabled"]:
            targets.append(destination)
        else:
            try:
                destination.unlink()
            except FileNotFoundError:
                pass

    source = wallpaper_source(settings)
    if source is None:
        return []

    written: list[Path] = []
    for destination in targets:
        if convert_wallpaper(source, destination):
            written.append(destination)
        else:
            raise RuntimeError(
                f"could not convert {source} for {destination}"
            )
    return written
