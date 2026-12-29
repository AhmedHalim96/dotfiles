"""Stdlib-only status probes for the native GTK bar and control center.

The implementation is split across focused modules (Wi-Fi, Bluetooth, audio,
battery, MPRIS, layouts and the background monitor); this package keeps the
historical ``peelbar.status`` import surface.
"""

from __future__ import annotations

from .audio import (
    audio_icon,
    brightness_icon,
    parse_pactl_sinks,
    parse_wpctl_volume,
    read_audio,
    read_brightness,
)
from .battery import (
    _pick_icon,
    _read_int,
    _read_text,
    read_battery,
    read_power_profile,
)
from .notifications import read_notifications
from .bluetooth import (
    BT_ICON_MAP,
    _empty_bluetooth,
    bluetooth_device_icon,
    parse_bluetooth_devices,
    parse_bluetooth_info,
    parse_bluetooth_show,
    read_bluetooth,
)
from .common import empty_mpris, run_command
from .events import (
    SystemStatusWatcher,
    access_point_network,
    build_profile_state,
    build_wifi_state,
    decode_ssid,
)
from .constants import (
    ART_CACHE_DIR,
    ART_FAILURE_TTL,
    BATTERY_LABELS,
    CHARGE_ICONS,
    DEFAULT_PLAYER_ICON,
    DISCHARGE_ICONS,
    EMPTY_MPRIS,
    IGNORED_PLAYERS,
    MAX_ART_BYTES,
    MPRIS_FORMAT,
    PLAYER_ICONS,
    PROFILE_ICONS,
    PROFILES,
    _ART_FAILURES,
)
from .layouts import (
    layout_display_name,
    parse_layouts,
    read_layouts,
)
from .monitor import StatusMonitor, collect_status, empty_status
from .mpris import (
    art_to_path,
    format_track_time,
    parse_mpris_payload,
    player_icon,
    player_label,
    read_mpris,
)
from .wifi import (
    _empty_wifi,
    parse_general_connection,
    parse_ip_address,
    parse_wifi_device,
    parse_wifi_list,
    read_wifi,
    split_nmcli_terse,
    wifi_icon,
)

__all__ = [
    "ART_CACHE_DIR",
    "ART_FAILURE_TTL",
    "BATTERY_LABELS",
    "BT_ICON_MAP",
    "CHARGE_ICONS",
    "DEFAULT_PLAYER_ICON",
    "DISCHARGE_ICONS",
    "EMPTY_MPRIS",
    "IGNORED_PLAYERS",
    "MAX_ART_BYTES",
    "MPRIS_FORMAT",
    "PLAYER_ICONS",
    "PROFILE_ICONS",
    "PROFILES",
    "StatusMonitor",
    "SystemStatusWatcher",
    "access_point_network",
    "art_to_path",
    "build_profile_state",
    "build_wifi_state",
    "decode_ssid",
    "audio_icon",
    "bluetooth_device_icon",
    "brightness_icon",
    "collect_status",
    "empty_mpris",
    "empty_status",
    "format_track_time",
    "layout_display_name",
    "parse_bluetooth_devices",
    "parse_bluetooth_info",
    "parse_bluetooth_show",
    "parse_general_connection",
    "parse_ip_address",
    "parse_layouts",
    "parse_mpris_payload",
    "parse_pactl_sinks",
    "parse_wifi_device",
    "parse_wifi_list",
    "parse_wpctl_volume",
    "player_icon",
    "player_label",
    "read_audio",
    "read_battery",
    "read_bluetooth",
    "read_brightness",
    "read_layouts",
    "read_mpris",
    "read_notifications",
    "read_power_profile",
    "read_wifi",
    "run_command",
    "split_nmcli_terse",
    "wifi_icon",
]
