"""Popup lifecycle, rendering loop and page dispatch for the control center."""

from __future__ import annotations

import json
import time

from .gtk import GLib, Gtk  # noqa: E402

from .constants import (  # noqa: E402
    PAGE_BATTERY,
    PAGE_BLUETOOTH,
    PAGE_BRIGHTNESS,
    PAGE_HOME,
    PAGE_NOTIFICATIONS,
    PAGE_POWER,
    PAGE_SOUND,
    PAGE_WIFI,
)


class ControlCenterPanelMixin:
    def apply_status(self, state: dict) -> None:
        self.state = state
        for entry in list(self.bar_widgets):
            self._apply_bar_entry(entry, state)
        if not self.active or self.panel_box is None:
            return
        now = time.monotonic()
        if now - self.last_action < 0.8:
            self._defer("render", 900, self._render_after_action)
            return
        self._apply_clock()
        self._apply_mpris_slot()
        self._render_panel()

    def apply_notification_status(self, status: dict) -> None:
        """Apply an immediate snapshot pushed by the notification client."""
        self.state["notifications"] = dict(status or {})
        for entry in list(self.bar_widgets):
            self._apply_bar_entry(entry, self.state)
        if not self.active or self.panel_box is None:
            return
        self.panel_signature = None
        self._apply_clock()
        self._apply_mpris_slot()
        self._render_panel(force=True)

    def _render_after_action(self) -> None:
        if not self.active:
            return
        if time.monotonic() - self.last_action < 0.5:
            self._defer("render", 600, self._render_after_action)
            return
        self._apply_clock()
        self._apply_mpris_slot()
        self._render_panel()

    def toggle(self, monitor_name: str, anchor: Gtk.Widget) -> None:
        if self.app.popups.is_open_for("control_center", monitor_name):
            self.app.popups.close()
        else:
            self.open(monitor_name, anchor)

    def open(
        self,
        monitor_name: str,
        anchor: Gtk.Widget,
        *,
        force: bool = False,
    ) -> None:
        if (
            not force
            and self.app.popups.is_open_for("control_center", monitor_name)
        ):
            return
        self.page = PAGE_HOME
        self.panel_signature = None
        self.last_action = 0.0
        self.active = True
        self.monitor_name = monitor_name
        self.app.status_monitor.set_detailed(True)
        self.app.status_monitor.refresh()
        self.app.popups.open(
            "control_center",
            monitor_name,
            anchor,
            self._build_panel_container,
            372,
            on_close=self._on_popup_closed,
            toggle=False,
        )
        self._render_panel(force=True)

    def _build_panel_container(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add_css_class("peel-cc-panel")
        self.panel_box = box
        return box

    def _on_popup_closed(self) -> None:
        self.cancel_pending()
        self.active = False
        self.monitor_name = None
        self.page = PAGE_HOME
        self.panel_box = None
        self.panel_signature = None
        self.mpris_slot = None
        self._mpris_signature = None
        self._mpris_refs = None
        self._hero_time_label = None
        self._hero_date_label = None
        self.app.status_monitor.set_detailed(False)

    def cancel_pending(self) -> None:
        for source in list(self._pending.values()):
            try:
                GLib.source_remove(source)
            except Exception:  # noqa: BLE001
                pass
        self._pending.clear()
        self._pending_values.clear()

    def _defer(self, key: str, delay_ms: int, callback) -> None:
        source = self._pending.pop(key, None)
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:  # noqa: BLE001
                pass

        def run() -> bool:
            self._pending.pop(key, None)
            callback()
            return False

        self._pending[key] = GLib.timeout_add(delay_ms, run)

    def _after_action(self, delay_ms: int = 350) -> None:
        self.last_action = time.monotonic()

        def refresh() -> bool:
            if self.app.status_monitor is not None:
                self.app.status_monitor.refresh()
            return False

        self._defer("refresh", delay_ms, refresh)

    def set_page(self, page: int) -> None:
        self.page = page
        self.panel_signature = None
        if self.app.status_monitor is not None:
            self.app.status_monitor.refresh()
        self._render_panel(force=True)

    def _page_state(self) -> dict:
        state = self.state or {}
        if self.page == PAGE_HOME:
            def subset(key: str, fields: tuple[str, ...]) -> dict:
                value = state.get(key) or {}
                return {field: value.get(field) for field in fields}

            return {
                "wifi": subset(
                    "wifi", ("enabled", "connected", "ssid", "signal", "icon")
                ),
                "bluetooth": subset(
                    "bluetooth",
                    (
                        "enabled",
                        "connected",
                        "discovering",
                        "connected_name",
                        "icon",
                    ),
                ),
                "audio": subset(
                    "audio", ("volume", "is_muted", "active_sink", "icon")
                ),
                "brightness": subset("brightness", ("pct", "icon")),
                "battery": subset("battery", ("capacity", "state", "icon")),
                "profile": subset("profile", ("active", "icon")),
                "notifications": subset(
                    "notifications", ("icon", "count", "dnd", "tooltip")
                ),
            }
        if self.page == PAGE_WIFI:
            return {"wifi": state.get("wifi")}
        if self.page == PAGE_BLUETOOTH:
            return {"bluetooth": state.get("bluetooth")}
        if self.page == PAGE_SOUND:
            return {"audio": state.get("audio")}
        if self.page == PAGE_BRIGHTNESS:
            return {"brightness": state.get("brightness")}
        if self.page == PAGE_BATTERY:
            return {
                "battery": state.get("battery"),
                "profile": state.get("profile"),
            }
        if self.page == PAGE_NOTIFICATIONS:
            return {"notifications": state.get("notifications")}
        return {}

    def _signature(self) -> tuple:
        page_state = self._page_state()
        try:
            payload = json.dumps(page_state, sort_keys=True, default=str)
        except (TypeError, ValueError):
            payload = repr(page_state)
        return (self.page, payload)

    def _render_panel(self, *, force: bool = False) -> None:
        if not self.active or self.panel_box is None:
            return
        signature = self._signature()
        if not force and signature == self.panel_signature:
            return
        self.panel_signature = signature
        self.mpris_slot = None
        self._mpris_signature = None
        self._mpris_refs = None
        self._hero_time_label = None
        self._hero_date_label = None
        self._clear_box(self.panel_box)
        self.panel_box.append(self._build_page())

    def _build_page(self) -> Gtk.Widget:
        builders = {
            PAGE_HOME: self._home_page,
            PAGE_WIFI: self._wifi_page,
            PAGE_BLUETOOTH: self._bluetooth_page,
            PAGE_SOUND: self._sound_page,
            PAGE_BRIGHTNESS: self._brightness_page,
            PAGE_BATTERY: self._battery_page,
            PAGE_NOTIFICATIONS: self._notifications_page,
            PAGE_POWER: self._power_page,
        }
        builder = builders.get(self.page, self._home_page)
        return builder()
