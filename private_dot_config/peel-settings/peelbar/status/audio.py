"""Audio, brightness and PulseAudio/WirePlumber probes."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from .common import run_command


def audio_icon(volume: int, muted: bool) -> str:
    if muted:
        return "󰝟"
    if volume > 70:
        return "󰕾"
    if volume > 30:
        return "󰖀"
    return "󰕿"


def parse_pactl_sinks(payload: str, default_name: str) -> dict:
    try:
        raw = json.loads(payload)
    except (TypeError, ValueError, json.JSONDecodeError):
        raw = []
    if not isinstance(raw, list):
        raw = []
    details: dict[str, tuple[int, bool]] = {}
    sinks: list[dict] = []
    for sink in raw:
        if not isinstance(sink, dict):
            continue
        name = str(sink.get("name") or "")
        if not name or "snd_aloop" in name:
            continue
        description = str(sink.get("description") or name)
        muted = bool(sink.get("mute"))
        volume = 0
        volume_map = sink.get("volume")
        if isinstance(volume_map, dict) and volume_map:
            channel = next(iter(volume_map.values()))
            if isinstance(channel, dict):
                pct_text = str(channel.get("value_percent") or "").strip()
                match = re.search(r"\d+(?:\.\d+)?", pct_text)
                if match:
                    volume = int(round(float(match.group())))
                else:
                    try:
                        volume = int(round(float(channel.get("value", 0)) / 65536.0 * 100))
                    except (TypeError, ValueError):
                        volume = 0
        volume = max(0, min(150, volume))
        details[name] = (volume, muted)
        sinks.append(
            {
                "id": name,
                "description": description,
                "is_default": name == default_name,
            }
        )
    chosen = ""
    if default_name in details:
        chosen = default_name
    elif not default_name and sinks:
        chosen = sinks[0]["id"]
    if chosen:
        for sink in sinks:
            sink["is_default"] = sink["id"] == chosen
    volume, muted = details.get(chosen, (0, False))
    active_name = "Unknown"
    for sink in sinks:
        if sink["id"] == chosen:
            active_name = sink["description"]
            break
    return {
        "volume": volume,
        "is_muted": muted,
        "active_sink": active_name,
        "sinks": sinks,
        "icon": audio_icon(volume, muted),
    }


def parse_wpctl_volume(text: str) -> tuple[int, bool]:
    match = re.search(r"Volume:\s*([0-9.]+)", text)
    volume = 0
    if match:
        try:
            volume = int(round(float(match.group(1)) * 100))
        except ValueError:
            volume = 0
    return max(0, min(150, volume)), "[MUTED]" in text


def read_audio() -> dict:
    if shutil.which("pactl") is not None:
        default_name = run_command(["pactl", "get-default-sink"], timeout=1.0).strip()
        payload = run_command(
            ["pactl", "--format=json", "list", "sinks"], timeout=1.5
        )
        if payload.strip():
            state = parse_pactl_sinks(payload, default_name)
            if state["sinks"]:
                return state
    if shutil.which("wpctl") is not None:
        volume, muted = parse_wpctl_volume(
            run_command(
                ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=1.0
            )
        )
        return {
            "volume": volume,
            "is_muted": muted,
            "active_sink": "Unknown",
            "sinks": [],
            "icon": audio_icon(volume, muted),
        }
    return {
        "volume": 0,
        "is_muted": False,
        "active_sink": "Unknown",
        "sinks": [],
        "icon": audio_icon(0, False),
    }


def brightness_icon(pct: int) -> str:
    if pct <= 33:
        return "󰃞"
    if pct <= 66:
        return "󰃟"
    if pct <= 90:
        return "󰃝"
    return "󰃠"


def read_brightness(root: Path | str | None = None) -> dict:
    """Read backlight percentage from sysfs, falling back to brightnessctl."""
    pct: int | None = None
    base = Path(root) if root is not None else Path("/sys/class/backlight")
    try:
        entries = sorted(base.iterdir())
    except OSError:
        entries = []
    for entry in entries:
        try:
            current = float((entry / "brightness").read_text(encoding="utf-8").strip())
            maximum = float(
                (entry / "max_brightness").read_text(encoding="utf-8").strip()
            )
        except (OSError, ValueError):
            continue
        if maximum > 0:
            pct = int(round(current / maximum * 100))
            break
    if pct is None and shutil.which("brightnessctl") is not None:
        try:
            current = float(run_command(["brightnessctl", "get"], timeout=0.8).strip())
            maximum = float(run_command(["brightnessctl", "max"], timeout=0.8).strip())
            if maximum > 0:
                pct = int(round(current / maximum * 100))
        except ValueError:
            pct = None
    if pct is None:
        pct = 100
    pct = max(0, min(100, pct))
    return {"pct": pct, "icon": brightness_icon(pct)}
