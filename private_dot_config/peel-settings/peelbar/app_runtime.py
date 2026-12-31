"""GTK bar application lifecycle, watcher callbacks and notification actions."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Gtk4LayerShell  # noqa: E402

from peelbar import data, hud, status  # noqa: E402
from peelbar.app_common import (  # noqa: E402
    APP_ID,
    DEFAULT_CONFIG,
    DEFAULT_READY,
    DEFAULT_STYLE,
    load_config,
    load_style,
    monitor_connector,
    run_command,
)
from peelbar.control_center import ControlCenter  # noqa: E402
from peelbar.notifications.client import NotificationClient  # noqa: E402
from peelbar.notifications.ui import PeelNotificationsUI  # noqa: E402
from peelbar.popups import (  # noqa: E402
    PopupManager,
    build_calendar_popup,
    build_layout_popup,
)
from peelgen.notifications import notification_status_from_state  # noqa: E402

class _PeelBarRuntimeMixin:
    # ------------------------------------------------------------------
    # Application lifecycle
    # ------------------------------------------------------------------

    def do_activate(self) -> None:  # noqa: N802 - GObject vfunc
        if self.windows:
            for window in self.windows:
                window.present()
            return
        display = Gdk.Display.get_default()
        if display is None:
            print("peel-bar: no Wayland display", file=sys.stderr)
            self.quit()
            return
        if not Gtk4LayerShell.is_supported():
            print("peel-bar: layer shell is not supported", file=sys.stderr)
            self.quit()
            return

        style_path = Path(os.environ.get("PEEL_BAR_STYLE", DEFAULT_STYLE))
        provider = Gtk.CssProvider()
        try:
            css = load_style(style_path)
        except OSError as exc:
            print(f"peel-bar: cannot read style: {exc}", file=sys.stderr)
            self.quit()
            return
        provider.load_from_data(css.encode("utf-8"), -1)
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        appearance = self.config.get("appearance") or {}
        configured = list(self.config.get("monitors") or [])
        by_name = {
            str(item.get("name") or ""): item
            for item in configured
            if str(item.get("name") or "")
        }
        monitors = []
        model = display.get_monitors()
        for index in range(model.get_n_items()):
            monitors.append(model.get_item(index))
        if not monitors:
            monitors = [None]

        built: set[str] = set()
        for index, gdk_monitor in enumerate(monitors):
            connector = monitor_connector(gdk_monitor) if gdk_monitor else ""
            monitor_cfg = by_name.get(connector)
            if monitor_cfg is None and index < len(configured):
                monitor_cfg = configured[index]
            monitor_cfg = monitor_cfg or {}
            monitor_name = str(
                monitor_cfg.get("name") or connector or f"Monitor {index}"
            )
            if monitor_name in built:
                continue
            built.add(monitor_name)
            self._build_window(
                display, gdk_monitor, monitor_name, monitor_cfg, appearance
            )
        if not self.windows:
            self._build_window(display, None, "Monitor 0", {}, appearance)

        self.focused_monitor = next(iter(self.monitor_windows), None)
        self._update_focused_monitor()
        self._start_watchers()
        self.status_monitor.start()
        self.system_status_watcher.start()
        if self.notifications_native:
            self.notification_client.start()
        self.audio_watcher.start()
        self.bluetooth_watcher.start()
        self.brightness_watcher.start()
        self.power_watcher.start()
        self.timer_stream.start()
        self._tick()
        self._update_network()
        self._update_stats()
        self._update_timer()
        GLib.timeout_add_seconds(1, self._tick)
        GLib.timeout_add_seconds(2, self._update_network)
        GLib.timeout_add_seconds(2, self._update_stats)
        self._refresh_weather()
        GLib.timeout_add_seconds(900, self._weather_timeout)
        GLib.timeout_add(250, self._write_ready)

    def shutdown_watchers(self) -> None:
        self._closing = True
        try:
            self.popups.close()
        except Exception:  # noqa: BLE001 - teardown must not raise
            pass
        self.control_center.cancel_pending()
        self.status_monitor.stop()
        self.system_status_watcher.stop()
        self.notification_client.stop()
        self.audio_watcher.stop()
        self.bluetooth_watcher.stop()
        self.brightness_watcher.stop()
        self.power_watcher.stop()
        self.timer_stream.stop()
        try:
            self.notifications_ui.close()
        except Exception:  # noqa: BLE001 - teardown must not raise
            pass
        for stream in self.streams:
            stream.stop()
        self.streams.clear()
        if self.caps_watcher is not None:
            self.caps_watcher.stop()
            self.caps_watcher = None

    def _status_callback(self, state: dict) -> None:
        def apply() -> bool:
            if not self._closing:
                self.control_center.apply_status(state)
                self._apply_status_huds(state)
            return False

        GLib.idle_add(apply)

    def _notification_callback(self, state: dict) -> None:
        if not isinstance(state, dict):
            return
        status_payload = notification_status_from_state(state)
        active = {
            int(cid)
            for cid in (state.get("active_ids") or [])
            if isinstance(cid, int) or str(cid).isdigit()
        }

        def apply() -> bool:
            if self._closing:
                return False
            if active - self._last_notification_active:
                self._update_focused_monitor()
            self._last_notification_active = active
            self.notifications_ui.apply_state(state)
            self.control_center.apply_notification_status(status_payload)
            # Keep the status snapshot in sync too, so later partial updates
            # (audio, brightness, ...) cannot revert the bar to a stale
            # notification count between fallback polls.
            self.status_monitor.apply_partial("notifications", status_payload)
            return False

        GLib.idle_add(apply)

    def _notification_drawer_request(self, action: str) -> None:
        def apply() -> bool:
            if self._closing or not self.notifications_native:
                return False
            if action == "open":
                self.open_notification_drawer()
            elif action == "close":
                self.close_notification_drawer()
            else:
                self.toggle_notification_drawer()
            return False

        GLib.idle_add(apply)

    def _apply_status_huds(self, state: dict) -> None:
        audio_state = state.get("audio")
        if isinstance(audio_state, dict):
            self._show_hud(self.hud_tracker.audio(audio_state))
        brightness_state = state.get("brightness")
        if isinstance(brightness_state, dict):
            self._show_hud(self.hud_tracker.brightness(brightness_state))
        battery_state = state.get("battery")
        if isinstance(battery_state, dict):
            self._show_hud(self.hud_tracker.power(battery_state))
        bluetooth_state = state.get("bluetooth")
        if isinstance(bluetooth_state, dict):
            self._show_hud(self.hud_tracker.bluetooth(bluetooth_state))

    def _system_status_event(self, kind: str, state: dict) -> None:
        self.status_monitor.apply_partial(kind, state)

    def _audio_hud_event(self, state: dict) -> None:
        self.status_monitor.apply_partial("audio", state)

    def _brightness_hud_event(self, state: dict) -> None:
        self.status_monitor.apply_partial("brightness", state)

    def _power_hud_event(self, state: dict) -> None:
        self.status_monitor.apply_partial("battery", state)

    def _bluetooth_hud_event(self, state: dict) -> None:
        self.status_monitor.apply_partial("bluetooth", state)

    def _show_hud(self, spec: dict | None) -> None:
        if not spec:
            return
        self._update_focused_monitor()
        try:
            self.notifications_ui.show_hud(**spec)
        except Exception as exc:  # noqa: BLE001 - HUD failures stay transient
            print(f"peel-bar: HUD failed: {exc}", file=sys.stderr)

    def _update_focused_monitor(self) -> None:
        if not self.monitor_windows:
            return
        if self.focused_monitor not in self.monitor_windows:
            self.focused_monitor = next(iter(self.monitor_windows), None)
        if shutil.which("mmsg") is None:
            return
        try:
            result = subprocess.run(
                ["mmsg", "get", "cursorpos"],
                capture_output=True,
                text=True,
                timeout=0.4,
            )
            payload = json.loads(result.stdout or "{}")
            monitor = str(payload.get("monitor") or "")
            if monitor in self.monitor_windows:
                self.focused_monitor = monitor
        except Exception:  # noqa: BLE001 - keep the last known monitor
            pass

    def _swaync_client(self, *args: str) -> bool:
        if shutil.which("swaync-client") is None:
            return False
        run_command(["swaync-client", *args])
        return True

    def toggle_notifications_dnd(self) -> None:
        if not self.notifications_native:
            self._swaync_client("--toggle-dnd")
            return
        if self.notification_client.connected:
            dnd = bool((self.notifications_ui.state or {}).get("dnd"))
            self.notification_client.set_dnd(not dnd)

    def clear_notifications(self) -> None:
        if not self.notifications_native:
            self._swaync_client("--close-all")
            return
        if self.notification_client.connected:
            self.notification_client.clear_all()

    def toggle_notification_drawer(self, monitor_name: str | None = None) -> None:
        if not self.notifications_native:
            self._swaync_client("--toggle-panel")
            return
        if self.notifications_ui.drawer_open:
            self.notifications_ui.close_drawer()
        else:
            self.open_notification_drawer(monitor_name)

    def open_notification_drawer(self, monitor_name: str | None = None) -> None:
        if not self.notifications_native:
            self._swaync_client("--open-panel")
            return
        self._update_focused_monitor()
        if monitor_name not in self.monitor_windows:
            monitor_name = self.focused_monitor
        self.notifications_ui.open_drawer(monitor_name)

    def close_notification_drawer(self) -> None:
        if not self.notifications_native:
            self._swaync_client("--close-panel")
            return
        try:
            self.notifications_ui.close_drawer()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    # Data streams
    # ------------------------------------------------------------------

    def _schedule(self, handler, payload) -> None:
        def run() -> bool:
            if not self._closing:
                handler(payload)
            return False

        GLib.idle_add(run)

    def _start_watchers(self) -> None:
        for topic, handler in (
            ("all-tags", self._apply_tags),
            ("keymode", self._apply_keymode),
            ("keyboardlayout", self._apply_keyboard),
        ):
            stream = data.MangoStream(
                topic, lambda payload, h=handler: self._schedule(h, payload)
            )
            stream.start()
            self.streams.append(stream)

        def caps_callback(active: bool) -> None:
            def run() -> bool:
                if not self._closing:
                    self._apply_caps(active)
                return False

            GLib.idle_add(run)

        self.caps_watcher = data.CapsWatcher(caps_callback)
        self.caps_watcher.start()

    def _apply_tags(self, payload) -> None:
        state = data.build_tags_state(payload)
        self.tags_state = state
        for monitor_name in self.tag_containers:
            self._render_tags(monitor_name)
        for monitor_name, label in self.layout_labels:
            symbol = state["active_layout"].get(monitor_name, "T")
            text = f"{data.layout_icon(symbol)} {symbol}"
            if label.get_label() != text:
                label.set_label(text)
            tooltip = f"Active layout: {symbol} (click to switch)"
            parent = label.get_parent()
            if parent is not None and parent.get_tooltip_text() != tooltip:
                parent.set_tooltip_text(tooltip)

    def _apply_keymode(self, payload) -> None:
        state = data.build_keymode_state(payload)
        for box, icon, label in self.keymode_widgets:
            for name in ("media", "apps", "passthrough"):
                box.remove_css_class(name)
            if state["visible"]:
                box.add_css_class(state["name"])
            icon.set_label(state["icon"])
            label.set_label(state["label"])
            box.set_visible(bool(state["visible"]))
            box.set_tooltip_text(f"Active key mode: {state['name']}")

    def _apply_caps(self, active: bool) -> None:
        for box in self.caps_widgets:
            box.set_visible(bool(active))

    def _apply_keyboard(self, payload) -> None:
        state = data.build_keyboard_state(payload)
        for box, label in self.kbd_widgets:
            label.set_label(state["short"])
            box.set_tooltip_text(
                f"Layout: {state['full']} (click to switch)"
            )
        self._show_hud(self.hud_tracker.keyboard(state["full"]))

    def _apply_weather(self, result: dict) -> None:
        self.weather_state = result
        for box, icon, temp in self.weather_widgets:
            for name in (
                "temp-cold",
                "temp-warm",
                "temp-hot",
                "temp-unknown",
            ):
                box.remove_css_class(name)
            box.add_css_class(str(result.get("temp_class") or "temp-unknown"))
            icon.set_label(str(result.get("icon") or ""))
            temp.set_label(str(result.get("temp") or "--"))
            box.set_tooltip_text(
                f"{result.get('desc', '')} (feels like {result.get('feels', '--')})"
            )
