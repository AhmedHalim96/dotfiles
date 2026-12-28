"""Combined status snapshots and the background polling thread."""

from __future__ import annotations

import copy
import threading

from .audio import audio_icon, brightness_icon, read_audio, read_brightness
from .battery import read_battery, read_power_profile
from .bluetooth import _empty_bluetooth, read_bluetooth
from .common import empty_mpris
from .constants import PROFILE_ICONS, PROFILES
from .mpris import read_mpris
from .mpris_dbus import MprisWatcher
from .notifications import read_notifications
from .wifi import _empty_wifi, read_wifi


def collect_status(
    detailed: bool = False,
    selected_player: str | None = None,
    fetch_art: bool = False,
    include_mpris: bool = True,
) -> dict:
    return {
        "wifi": read_wifi(),
        "bluetooth": read_bluetooth(detailed=detailed),
        "audio": read_audio(),
        "brightness": read_brightness(),
        "battery": read_battery(),
        "profile": read_power_profile(),
        "notifications": read_notifications(),
        "mpris": (
            read_mpris(selected_player, fetch_art=fetch_art and detailed)
            if detailed and include_mpris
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
        "notifications": {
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
        # Serialize status callbacks from the poller thread and the D-Bus
        # watcher thread so a slower full poll cannot overwrite a newer MPRIS
        # snapshot.
        self._callback_lock = threading.Lock()
        # Keep the latest MPRIS snapshot so non-detailed polls (and a fresh
        # control-center open) do not wipe the now-playing card.
        self._mpris_cache: dict | None = None
        self._last_state: dict | None = None
        self._watcher: MprisWatcher | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        watcher = MprisWatcher(
            self._on_mpris,
            selected_player=self._selected_player,
            on_failure=self._on_mpris_failure,
        )
        self._watcher = watcher
        try:
            watcher.start()
        except Exception as exc:  # noqa: BLE001 - polling fallback stays usable
            print(f"peel-bar: MPRIS watcher start failed: {exc}")
        self._thread = threading.Thread(
            target=self._run, name="peelbar-status", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        watcher = self._watcher
        if watcher is not None:
            try:
                watcher.stop()
            except Exception:  # noqa: BLE001 - teardown must not raise
                pass

    def refresh(self) -> None:
        self._wake.set()
        watcher = self._watcher
        if watcher is not None:
            try:
                watcher.refresh()
            except Exception:  # noqa: BLE001
                pass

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
        watcher = self._watcher
        if changed and watcher is not None:
            try:
                watcher.set_selected_player(player)
            except Exception:  # noqa: BLE001
                pass
        if changed and not self._watcher_active():
            self._wake.set()

    def _watcher_active(self) -> bool:
        watcher = self._watcher
        return bool(watcher is not None and watcher.active)

    def _on_mpris_failure(self) -> None:
        # The D-Bus watcher fell back to playerctl polling on the next poll.
        self._wake.set()

    def _on_mpris(self, mpris: dict | None) -> None:
        payload = copy.deepcopy(mpris or empty_mpris())
        with self._callback_lock:
            if self._stop.is_set():
                return
            with self._state_lock:
                self._mpris_cache = copy.deepcopy(payload)
                base = self._last_state
                if base is None:
                    # Wait for the first full status poll; it will merge the
                    # cached MPRIS snapshot instead of flashing defaults.
                    return
                state = copy.deepcopy(base)
                state["mpris"] = copy.deepcopy(payload)
                self._last_state = copy.deepcopy(state)
            try:
                self.callback(state)
            except Exception as exc:  # noqa: BLE001
                print(f"peel-bar: status callback failed: {exc}")

    def _collect(self, detailed: bool, selected_player: str | None) -> dict:
        watcher_active = self._watcher_active()
        if watcher_active:
            state = collect_status(
                detailed=detailed,
                selected_player=selected_player,
                fetch_art=detailed,
                include_mpris=False,
            )
        else:
            state = collect_status(
                detailed=detailed,
                selected_player=selected_player,
                fetch_art=detailed,
            )
        if watcher_active:
            with self._state_lock:
                mpris = (
                    copy.deepcopy(self._mpris_cache)
                    if self._mpris_cache is not None
                    else empty_mpris()
                )
            state["mpris"] = mpris
        elif detailed:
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
                with self._callback_lock:
                    if self._stop.is_set():
                        break
                    if self._watcher_active():
                        with self._state_lock:
                            if self._mpris_cache is not None:
                                state["mpris"] = copy.deepcopy(
                                    self._mpris_cache
                                )
                    with self._state_lock:
                        self._last_state = copy.deepcopy(state)
                    try:
                        self.callback(state)
                    except Exception as exc:  # noqa: BLE001
                        print(f"peel-bar: status callback failed: {exc}")
            wait = self.detailed_interval if detailed else self.interval
            self._wake.wait(wait)
