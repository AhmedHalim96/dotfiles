"""Stdlib-only status probes for the native GTK bar and control center.

Every reader returns a plain dictionary so the parsers can be tested without
a display, NetworkManager or BlueZ. Background polling lives in
``StatusMonitor``; GTK callbacks are responsible for bouncing results onto the
main loop.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .data import layout_icon

PROFILE_ICONS = {
    "performance": "󰓅",
    "balanced": "󰾅",
    "power-saver": "󰌪",
}
PROFILES = [
    {"id": "power-saver", "name": "Power Saver", "icon": "󰌪"},
    {"id": "balanced", "name": "Balanced", "icon": "󰾅"},
    {"id": "performance", "name": "Performance", "icon": "󰓅"},
]

PLAYER_ICONS = {
    "spotify": "󰓇",
    "firefox": "󰈹",
    "firefox-esr": "󰈹",
    "librewolf": "󰈹",
    "vlc": "󰕼",
    "mpv": "󰎁",
}
DEFAULT_PLAYER_ICON = "󰎈"
IGNORED_PLAYERS = {"playerctld", "org.mpris.MediaPlayer2.playerctld"}
MPRIS_FORMAT = (
    "{{status}}\x1f{{title}}\x1f{{artist}}\x1f{{album}}\x1f"
    "{{mpris:artUrl}}\x1f{{mpris:length}}\x1f{{position}}\x1f"
    "{{shuffle}}\x1f{{loop}}"
)
ART_CACHE_DIR = (
    Path.home() / ".cache/peel-bar/mpris-art"
)
MAX_ART_BYTES = 5 * 1024 * 1024
ART_FAILURE_TTL = 30.0
_ART_FAILURES: dict[str, float] = {}

DISCHARGE_ICONS = (
    (10, "󰂃"),
    (20, "󰁺"),
    (30, "󰁻"),
    (40, "󰁼"),
    (50, "󰁽"),
    (60, "󰁾"),
    (70, "󰁿"),
    (80, "󰂀"),
    (90, "󰂁"),
    (99, "󰂂"),
    (100, "󰁹"),
)
CHARGE_ICONS = (
    (10, "󰢜"),
    (20, "󰂆"),
    (30, "󰂇"),
    (40, "󰂈"),
    (50, "󰢝"),
    (60, "󰂉"),
    (70, "󰢞"),
    (80, "󰂊"),
    (90, "󰂋"),
    (100, "󰂅"),
)
BATTERY_LABELS = {
    "charging": "Charging",
    "full": "Full",
    "connected": "Plugged in",
    "discharging": "Discharging",
    "low": "Low battery",
    "critical": "Critical battery",
    "unknown": "Unknown",
}

EMPTY_MPRIS = {
    "visible": False,
    "status": "stopped",
    "title": "",
    "artist": "",
    "album": "",
    "art": "",
    "player": "",
    "player_icon": DEFAULT_PLAYER_ICON,
    "shuffle": False,
    "loop": "None",
    "can_seek": False,
    "position": 0.0,
    "length": 0.0,
    "position_text": "0:00",
    "length_text": "0:00",
    "index": 0,
    "count": 0,
    "players": [],
}


def empty_mpris() -> dict:
    return dict(EMPTY_MPRIS, players=[])


def run_command(args: list[str], timeout: float = 1.5) -> str:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout or ""


# ---------------------------------------------------------------------------
# Wi-Fi / NetworkManager
# ---------------------------------------------------------------------------

def split_nmcli_terse(line: str) -> list[str]:
    """Split one ``nmcli -t`` row, honouring backslash-escaped colons."""
    fields: list[str] = []
    current: list[str] = []
    escaped = False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    if escaped:
        current.append("\\")
    fields.append("".join(current))
    return fields


def wifi_icon(signal: int, enabled: bool = True) -> str:
    if not enabled:
        return "󰤭"
    if signal <= 0:
        return "󰤯"
    if signal <= 25:
        return "󰤟"
    if signal <= 50:
        return "󰤢"
    if signal <= 75:
        return "󰤥"
    return "󰤨"


def parse_wifi_list(text: str) -> list[dict]:
    by_ssid: dict[str, dict] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = split_nmcli_terse(line)
        if len(fields) < 4:
            continue
        in_use, ssid, signal_text, security = fields[:4]
        ssid = ssid.strip()
        if not ssid:
            continue
        try:
            signal = int(float(signal_text or 0))
        except ValueError:
            signal = 0
        active = in_use.strip().lower() == "yes"
        item = {
            "ssid": ssid,
            "signal": signal,
            "security": security.strip() or "Open",
            "active": active,
            "icon": wifi_icon(signal, True),
        }
        previous = by_ssid.get(ssid)
        if (
            previous is None
            or active
            or (not previous["active"] and signal > previous["signal"])
        ):
            by_ssid[ssid] = item
    return sorted(
        by_ssid.values(),
        key=lambda item: (not item["active"], -item["signal"], item["ssid"]),
    )


def parse_wifi_device(text: str) -> str:
    for line in text.splitlines():
        fields = split_nmcli_terse(line)
        if len(fields) >= 3 and fields[1] == "wifi" and fields[2].startswith("connected"):
            return fields[0].strip()
    return ""


def parse_ip_address(text: str) -> str:
    match = re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text)
    return match.group(0) if match else ""


def parse_general_connection(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("GENERAL.CONNECTION:"):
            return line.split(":", 1)[1].strip()
    return ""


def _empty_wifi(enabled: bool = False) -> dict:
    return {
        "enabled": enabled,
        "connected": False,
        "ssid": "",
        "signal": 0,
        "icon": wifi_icon(0, enabled),
        "ip": "",
        "networks": [],
    }


def read_wifi() -> dict:
    if shutil.which("nmcli") is None:
        return _empty_wifi(False)
    radio = run_command(["nmcli", "radio", "wifi"], timeout=1.2)
    enabled = radio.strip().lower() == "enabled"
    state = _empty_wifi(enabled)
    if not enabled:
        return state
    networks = parse_wifi_list(
        run_command(
            [
                "nmcli",
                "-t",
                "-f",
                "ACTIVE,SSID,SIGNAL,SECURITY",
                "device",
                "wifi",
                "list",
                "--rescan",
                "no",
            ],
            timeout=1.5,
        )
    )
    state["networks"] = networks
    active = next((item for item in networks if item["active"]), None)
    device = parse_wifi_device(
        run_command(
            ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", "status"],
            timeout=1.2,
        )
    )
    connected = active is not None or bool(device)
    state["connected"] = connected
    if active is not None:
        state["ssid"] = active["ssid"]
        state["signal"] = active["signal"]
    elif device:
        connection = parse_general_connection(
            run_command(
                ["nmcli", "-t", "-f", "GENERAL.CONNECTION", "device", "show", device],
                timeout=1.0,
            )
        )
        state["ssid"] = connection
    state["icon"] = wifi_icon(state["signal"], connected)
    if device:
        state["ip"] = parse_ip_address(
            run_command(
                ["nmcli", "-g", "IP4.ADDRESS", "device", "show", device],
                timeout=1.0,
            )
        )
    return state


# ---------------------------------------------------------------------------
# Bluetooth / BlueZ
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Audio / brightness
# ---------------------------------------------------------------------------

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


def read_brightness() -> dict:
    pct = 100
    if shutil.which("brightnessctl") is not None:
        try:
            current = float(run_command(["brightnessctl", "get"], timeout=0.8).strip())
            maximum = float(run_command(["brightnessctl", "max"], timeout=0.8).strip())
            if maximum > 0:
                pct = int(round(current / maximum * 100))
        except ValueError:
            pct = 100
    pct = max(0, min(100, pct))
    return {"pct": pct, "icon": brightness_icon(pct)}


# ---------------------------------------------------------------------------
# Battery / power profile / notifications
# ---------------------------------------------------------------------------

def _read_text(path: Path, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return default


def _read_int(path: Path, default: int = 0) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return default


def _pick_icon(icons: tuple[tuple[int, str], ...], capacity: int) -> str:
    for limit, glyph in icons:
        if capacity <= limit:
            return glyph
    return icons[-1][1]


def read_battery(root: Path | str | None = None) -> dict:
    supply_root = Path(root) if root is not None else Path("/sys/class/power_supply")
    try:
        supplies = list(supply_root.iterdir())
    except OSError:
        supplies = []
    batteries = []
    ac_online = False
    for supply in supplies:
        supply_type = _read_text(supply / "type")
        if supply_type == "Battery":
            batteries.append(supply)
        elif supply_type == "Mains":
            ac_online = ac_online or _read_int(supply / "online") == 1
    if not batteries:
        return {
            "capacity": 0,
            "status": "Unknown",
            "connected": False,
            "state": "unknown",
            "icon": "󰂑",
            "label": "No battery",
        }
    capacity = round(
        sum(_read_int(battery / "capacity") for battery in batteries)
        / len(batteries)
    )
    status = _read_text(batteries[0] / "status", "Unknown") or "Unknown"
    connected = ac_online or status in {"Charging", "Full", "Not charging"}
    if status == "Charging":
        state = "charging"
    elif status == "Full":
        state = "full"
    elif status == "Not charging":
        state = "connected"
    elif status == "Discharging":
        state = "critical" if capacity <= 15 else ("low" if capacity <= 30 else "discharging")
    elif connected:
        state = "connected"
    else:
        state = "unknown"
    if state in {"charging", "full", "connected"}:
        icon = _pick_icon(CHARGE_ICONS, capacity)
    elif state == "critical":
        icon = "󰂃"
    elif state == "unknown":
        icon = "󰂑"
    else:
        icon = _pick_icon(DISCHARGE_ICONS, capacity)
    return {
        "capacity": capacity,
        "status": status,
        "connected": connected,
        "state": state,
        "icon": icon,
        "label": BATTERY_LABELS[state],
    }


def read_power_profile() -> dict:
    active = "balanced"
    if shutil.which("powerprofilesctl") is not None:
        text = run_command(["powerprofilesctl", "get"], timeout=1.0).strip()
        if text in PROFILE_ICONS:
            active = text
    return {
        "active": active,
        "icon": PROFILE_ICONS.get(active, "󰾅"),
        "profiles": [dict(item) for item in PROFILES],
    }


def read_swaync() -> dict:
    if shutil.which("swaync-client") is None:
        return {
            "icon": "",
            "count": 0,
            "dnd": False,
            "tooltip": "swaync-client missing",
        }
    dnd_text = run_command(["swaync-client", "-D", "-sw"], timeout=1.0).strip().lower()
    count_text = run_command(["swaync-client", "-c", "-sw"], timeout=1.0).strip()
    match = re.search(r"\d+", count_text)
    count = int(match.group()) if match else 0
    dnd = dnd_text == "true" or dnd_text.startswith("true")
    tooltip = "Do Not Disturb" if dnd else f"{count} unread"
    return {
        "icon": "" if dnd else "",
        "count": count,
        "dnd": dnd,
        "tooltip": tooltip,
    }


# ---------------------------------------------------------------------------
# MPRIS (playerctl)
# ---------------------------------------------------------------------------

def player_icon(player_name: str) -> str:
    base = player_name.split(".", 1)[0].lower()
    return PLAYER_ICONS.get(base, DEFAULT_PLAYER_ICON)


def player_label(player_name: str) -> str:
    base = player_name.split(".", 1)[0]
    return base.replace("_", " ").replace("-", " ").strip().title() or player_name


def format_track_time(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def parse_mpris_payload(text: str) -> dict | None:
    parts = text.rstrip("\n").split("\x1f")
    if len(parts) < 9:
        return None
    (
        status,
        title,
        artist,
        album,
        art_url,
        length_text,
        position_text,
        shuffle_text,
        loop,
    ) = parts[:9]

    def number(value: str) -> float:
        try:
            return float(value.strip())
        except ValueError:
            return 0.0

    length = number(length_text) / 1_000_000.0
    position = number(position_text) / 1_000_000.0
    return {
        "status": status.strip().lower() or "stopped",
        "title": " ".join(title.split()),
        "artist": " ".join(artist.split()),
        "album": " ".join(album.split()),
        "art_url": art_url.strip(),
        "length": max(0.0, length),
        "position": max(0.0, position),
        "shuffle": shuffle_text.strip().lower() == "true",
        "loop": (loop.strip() or "None"),
        "can_seek": length > 0,
    }


def art_to_path(url: str, fetch: bool = True) -> str:
    if not isinstance(url, str) or not url:
        return ""
    if url.startswith("file://"):
        parsed = urllib.parse.urlparse(url)
        path = urllib.parse.unquote(parsed.path)
        return path if Path(path).is_file() else ""
    if not url.startswith(("http://", "https://")):
        return url if Path(url).expanduser().is_file() else ""
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
    try:
        ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ""
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".img"):
        cached = ART_CACHE_DIR / f"{digest}{ext}"
        if cached.is_file() and cached.stat().st_size > 0:
            return str(cached)
    if not fetch:
        return ""
    now = time.monotonic()
    if _ART_FAILURES.get(url, 0.0) > now:
        return ""
    try:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
                )
            },
        )
        with urllib.request.urlopen(request, timeout=4) as response:
            content_type = (response.headers.get_content_type() or "").lower()
            data = response.read(MAX_ART_BYTES + 1)
        if not data or len(data) > MAX_ART_BYTES:
            raise ValueError("empty or oversized artwork")
        ext = {
            "image/jpeg": ".jpg",
            "image/jpg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp",
            "image/gif": ".gif",
            "image/bmp": ".bmp",
        }.get(content_type, ".img")
        destination = ART_CACHE_DIR / f"{digest}{ext}"
        temporary = destination.with_name(f"{destination.name}.{time.time_ns()}.tmp")
        temporary.write_bytes(data)
        temporary.replace(destination)
        return str(destination)
    except Exception:
        _ART_FAILURES[url] = time.monotonic() + ART_FAILURE_TTL
        return ""


def read_mpris(selected_player: str | None = None, fetch_art: bool = False) -> dict:
    if shutil.which("playerctl") is None:
        return empty_mpris()
    raw_players = run_command(["playerctl", "-l"], timeout=1.2)
    names = [
        name.strip()
        for name in raw_players.splitlines()
        if name.strip() and name.strip() not in IGNORED_PLAYERS
    ]
    if not names:
        return empty_mpris()
    entries: list[dict] = []
    for name in names[:16]:
        parsed = parse_mpris_payload(
            run_command(
                ["playerctl", "--player", name, "metadata", "--format", MPRIS_FORMAT],
                timeout=1.2,
            )
        )
        if parsed is None:
            parsed = {
                "status": "stopped",
                "title": "",
                "artist": "",
                "album": "",
                "art_url": "",
                "length": 0.0,
                "position": 0.0,
                "shuffle": False,
                "loop": "None",
                "can_seek": False,
            }
        if parsed["status"] == "stopped" and not parsed["title"]:
            continue
        parsed["player"] = name
        parsed["player_icon"] = player_icon(name)
        parsed["label"] = player_label(name)
        parsed["art"] = art_to_path(parsed.pop("art_url"), fetch=fetch_art)
        entries.append(parsed)
    if not entries:
        return empty_mpris()
    chosen = None
    if selected_player:
        chosen = next((item for item in entries if item["player"] == selected_player), None)
    if chosen is None:
        chosen = next(
            (item for item in entries if item["status"] == "playing"),
            entries[0],
        )
    selected_index = entries.index(chosen) + 1
    state = {
        "visible": True,
        "status": chosen["status"],
        "title": chosen["title"],
        "artist": chosen["artist"],
        "album": chosen["album"],
        "art": chosen["art"],
        "player": chosen["player"],
        "player_icon": chosen["player_icon"],
        "shuffle": chosen["shuffle"],
        "loop": chosen["loop"],
        "can_seek": chosen["can_seek"],
        "position": chosen["position"],
        "length": chosen["length"],
        "position_text": format_track_time(chosen["position"]),
        "length_text": format_track_time(chosen["length"]),
        "index": selected_index,
        "count": len(entries),
        "players": [
            {
                "index": index,
                "player": item["player"],
                "label": item["label"],
                "active": index == selected_index,
            }
            for index, item in enumerate(entries, start=1)
        ],
    }
    return state


# ---------------------------------------------------------------------------
# Combined snapshot and background poller
# ---------------------------------------------------------------------------

def collect_status(
    detailed: bool = False,
    selected_player: str | None = None,
    fetch_art: bool = False,
) -> dict:
    return {
        "wifi": read_wifi(),
        "bluetooth": read_bluetooth(detailed=detailed),
        "audio": read_audio(),
        "brightness": read_brightness(),
        "battery": read_battery(),
        "profile": read_power_profile(),
        "swaync": read_swaync(),
        "mpris": (
            read_mpris(selected_player, fetch_art=fetch_art and detailed)
            if detailed
            else empty_mpris()
        ),
    }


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


def empty_status() -> dict:
    """Return a fresh status snapshot for widgets built before the first poll."""
    return {
        "wifi": _empty_wifi(False),
        "bluetooth": _empty_bluetooth(False),
        "audio": {
            "volume": 0,
            "is_muted": False,
            "active_sink": "Unknown",
            "sinks": [],
            "icon": audio_icon(0, False),
        },
        "brightness": {"pct": 100, "icon": brightness_icon(100)},
        "battery": {
            "capacity": 0,
            "status": "Unknown",
            "connected": False,
            "state": "unknown",
            "icon": "󰂑",
            "label": "No battery",
        },
        "profile": {
            "active": "balanced",
            "icon": PROFILE_ICONS["balanced"],
            "profiles": [dict(item) for item in PROFILES],
        },
        "swaync": {
            "icon": "",
            "count": 0,
            "dnd": False,
            "tooltip": "0 unread",
        },
        "mpris": empty_mpris(),
    }


class StatusMonitor:
    """Poll system status in a background thread and invoke ``callback``."""

    def __init__(self, callback, interval: float = 5.0, detailed_interval: float = 2.5):
        self.callback = callback
        self.interval = interval
        self.detailed_interval = detailed_interval
        self._detailed = False
        self._selected_player: str | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._state_lock = threading.Lock()

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name="peelbar-status", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def refresh(self) -> None:
        self._wake.set()

    def set_detailed(self, detailed: bool) -> None:
        with self._state_lock:
            changed = self._detailed != detailed
            self._detailed = detailed
        if changed:
            self._wake.set()

    def set_selected_player(self, player: str | None) -> None:
        with self._state_lock:
            changed = self._selected_player != player
            self._selected_player = player
        if changed:
            self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            with self._state_lock:
                detailed = self._detailed
                selected_player = self._selected_player
            try:
                state = collect_status(
                    detailed=detailed,
                    selected_player=selected_player,
                    fetch_art=detailed,
                )
            except Exception as exc:  # noqa: BLE001 - keep the poller alive
                print(f"peel-bar: status probe failed: {exc}")
                state = None
            if state is not None and not self._stop.is_set():
                try:
                    self.callback(state)
                except Exception as exc:  # noqa: BLE001
                    print(f"peel-bar: status callback failed: {exc}")
            wait = self.detailed_interval if detailed else self.interval
            self._wake.wait(wait)
