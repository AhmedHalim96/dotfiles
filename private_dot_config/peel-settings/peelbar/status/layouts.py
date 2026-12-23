"""Keyboard layout probes for the MangoWC session."""

from __future__ import annotations

import json
import shutil

from ..data import layout_icon
from .common import run_command


def parse_layouts(text: str) -> list[dict]:
    try:
        payload = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    raw = payload.get("layouts") if isinstance(payload, dict) else payload
    if not isinstance(raw, list):
        return []
    layouts = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        symbol = str(item.get("symbol") or "")
        name = str(item.get("name") or "")
        if not name:
            continue
        layouts.append(
            {
                "name": name,
                "label": layout_display_name(name),
                "symbol": symbol,
                "icon": str(item.get("icon") or layout_icon(symbol)),
            }
        )
    return layouts


def layout_display_name(name: str) -> str:
    base = str(name or "").strip()
    if not base:
        return ""
    return " ".join(part.capitalize() for part in base.replace("-", "_").split("_") if part)


def read_layouts() -> list[dict]:
    if shutil.which("mmsg") is None:
        return []
    return parse_layouts(run_command(["mmsg", "get", "layouts"], timeout=1.0))
