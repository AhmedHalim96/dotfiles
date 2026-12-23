"""Wi-Fi / NetworkManager status probes."""

from __future__ import annotations

import re
import shutil

from .common import run_command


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
