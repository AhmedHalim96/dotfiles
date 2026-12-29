"""Control-center commands, volume/brightness debouncing and player actions."""

from __future__ import annotations

import shutil
import time

from .util import spawn  # noqa: E402


class ControlCenterActionsMixin:
    def _toggle_wifi(self) -> None:
        enabled = bool((self.state.get("wifi") or {}).get("enabled"))
        self._action(["nmcli", "radio", "wifi", "off" if enabled else "on"])

    def _toggle_bluetooth(self) -> None:
        enabled = bool((self.state.get("bluetooth") or {}).get("enabled"))
        self._action(["bluetoothctl", "power", "off" if enabled else "on"])

    def _connect_wifi(self, ssid: str) -> None:
        if not ssid:
            return
        self._action(["nmcli", "device", "wifi", "connect", ssid])

    def _toggle_scan(self) -> None:
        discovering = bool((self.state.get("bluetooth") or {}).get("discovering"))
        if discovering:
            self._action(["bluetoothctl", "scan", "off"])
        else:
            self._action(["bluetoothctl", "-t", "60", "--", "scan", "on"])

    def _open_bluetoothctl(self) -> None:
        if shutil.which("kitty"):
            spawn(
                [
                    "kitty",
                    "--name",
                    "float-term",
                    "-e",
                    "bluetoothctl",
                ]
            )
            self.app.popups.close()
        else:
            self._action(["bluetoothctl"])

    def _bluetooth_power_device(self, mac: str, connected: bool) -> None:
        if not mac:
            return
        self._action(["bluetoothctl", "disconnect" if connected else "connect", mac])

    def _volume_scroll(self, direction: str) -> None:
        if not shutil.which("wpctl"):
            return
        value = "5%+" if direction == "up" else "5%-"
        self._action(["wpctl", "set-volume", "-l", "1.5", "@DEFAULT_AUDIO_SINK@", value])

    def _brightness_scroll(self, direction: str) -> None:
        if not shutil.which("brightnessctl"):
            return
        self._action(["brightnessctl", "set", "5%+" if direction == "up" else "5%-"])

    def _toggle_mute(self) -> None:
        self._action(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])

    def _set_sink(self, sink_id: str) -> None:
        if sink_id:
            self._action(["pactl", "set-default-sink", sink_id])

    def _notification_client(self):
        return getattr(self.app, "notification_client", None)

    def _toggle_dnd(self) -> None:
        toggle = getattr(self.app, "toggle_notifications_dnd", None)
        if toggle is not None:
            toggle()
            return
        client = self._notification_client()
        if client is None or not client.connected:
            return
        dnd = bool((self.state.get("notifications") or {}).get("dnd"))
        client.set_dnd(not dnd)

    def _toggle_notification_drawer(self, monitor_name: str | None = None) -> None:
        toggle = getattr(self.app, "toggle_notification_drawer", None)
        if toggle is not None:
            toggle(monitor_name or self.monitor_name)

    def _open_notification_center(self) -> None:
        open_drawer = getattr(self.app, "open_notification_drawer", None)
        if open_drawer is not None:
            open_drawer(self.monitor_name)
        else:
            self.app.popups.close()

    def _clear_notifications(self) -> None:
        clear = getattr(self.app, "clear_notifications", None)
        if clear is not None:
            clear()
            return
        client = self._notification_client()
        if client is not None and client.connected:
            client.clear_all()

    def _queue_volume(self, value: float) -> None:
        volume = max(0, min(150, int(round(value))))
        self._pending_values["volume"] = volume
        self._after_action(450)

        def apply() -> None:
            target = self._pending_values.pop("volume", volume)
            if not shutil.which("wpctl"):
                return
            spawn(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{target}%"])
            self.app.status_monitor.refresh()

        self._defer("volume", 120, apply)

    def _queue_brightness(self, value: float) -> None:
        pct = max(1, min(100, int(round(value))))
        self._pending_values["brightness"] = pct
        self._after_action(450)

        def apply() -> None:
            target = self._pending_values.pop("brightness", pct)
            if not shutil.which("brightnessctl"):
                return
            spawn(["brightnessctl", "set", f"{target}%"])
            self.app.status_monitor.refresh()

        self._defer("brightness", 100, apply)

    def _queue_seek(self, player: str, value: float) -> None:
        if not player:
            return
        self._pending_values["seek_player"] = player
        self._pending_values["seek_value"] = max(0.0, float(value))
        self._after_action(600)

        def apply() -> None:
            target_player = str(self._pending_values.pop("seek_player", player))
            target = float(self._pending_values.pop("seek_value", value))
            spawn(
                [
                    "playerctl",
                    "--player",
                    target_player,
                    "position",
                    str(int(target)),
                ]
            )
            self.app.status_monitor.refresh()

        self._defer("seek", 180, apply)

    def _player_action(self, player: str, *args: str) -> None:
        if not player:
            return
        self._action(["playerctl", "--player", player, *args])

    def _select_player(self, player: str) -> None:
        if not player:
            return
        self.last_action = time.monotonic()
        self.app.status_monitor.set_selected_player(player)
        self.app.status_monitor.refresh()

    def _cycle_loop(self, player: str, current: str) -> None:
        if not player:
            return
        next_mode = {
            "None": "Playlist",
            "Playlist": "Track",
            "Track": "None",
        }.get(str(current or "None"), "None")
        self._action(["playerctl", "--player", player, "loop", next_mode])
