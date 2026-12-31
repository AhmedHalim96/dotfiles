"""Shared constants and setup helpers for the GTK bar application."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

APP_ID = "dev.ahmed.PeelBar"
DEFAULT_CONFIG = Path.home() / ".config/peel-bar/config.json"
DEFAULT_STYLE = Path.home() / ".config/peel-bar/style.css"
DEFAULT_READY = (
    Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    / "peel-bar/ready"
)


def load_config(path: Path) -> dict:
    data_json = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data_json, dict):
        raise ValueError("bar config must be a JSON object")
    return data_json


def load_style(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def monitor_connector(monitor) -> str:
    getter = getattr(monitor, "get_connector", None)
    if getter is None:
        return ""
    try:
        return getter() or ""
    except Exception:  # noqa: BLE001 - connector is optional across GDK versions
        return ""


def run_command(args: list[str]) -> None:
    try:
        subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        print(f"peel-bar: command failed ({' '.join(args)}): {exc}", file=sys.stderr)


