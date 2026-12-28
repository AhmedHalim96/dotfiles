"""Combined status snapshots and the background polling thread."""

from __future__ import annotations

import copy
import threading

from .audio import audio_icon, brightness_icon, read_audio, read_brightness
from .battery import read_battery, read_power_profile, read_swaync
from .bluetooth import _empty_bluetooth, read_bluetooth
from .common import empty_mpris
from .constants import PROFILE_ICONS, PROFILES
from .mpris import read_mpris
from .wifi import _empty_wifi, read_wifi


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
        # Keep the last detailed MPRIS snapshot so non-detailed polls (and a
        # fresh control-center open) do not wipe the now-playing card before
        # the next detailed probe finishes.
        self._mpris_cache: dict | None = None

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

    def _collect(self, detailed: bool, selected_player: str | None) -> dict:
        state = collect_status(
            detailed=detailed,
            selected_player=selected_player,
            fetch_art=detailed,
        )
        if detailed:
            self._mpris_cache = copy.deepcopy(
                state.get("mpris") or empty_mpris()
            )
        elif self._mpris_cache is not None:
            state["mpris"] = copy.deepcopy(self._mpris_cache)
        return state

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            with self._state_lock:
                detailed = self._detailed
                selected_player = self._selected_player
            try:
                state = self._collect(detailed, selected_player)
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
