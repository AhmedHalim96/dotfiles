"""Native GTK4 quick-settings / control-center for the Peel bar.

Ported from the eww control center, but built from plain GTK widgets without
extra dependencies.  The bar's status monitor feeds it a dictionary from
``peelbar.status.collect_status``; the panel is rebuilt in place while open so
all tiles and detail pages stay live without recreating the layer surface.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import status  # noqa: E402

PAGE_HOME = 0
PAGE_WIFI = 1
PAGE_BLUETOOTH = 2
PAGE_SOUND = 3
PAGE_BRIGHTNESS = 4
PAGE_BATTERY = 5
PAGE_NOTIFICATIONS = 6
PAGE_POWER = 7


def spawn(args: list[str], input_text: str | None = None) -> None:
    """Fire and forget a command, optionally feeding its stdin."""
    try:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except OSError as exc:
        print(f"peel-bar: command failed ({' '.join(args)}): {exc}")
        return
    if input_text is not None and proc.stdin is not None:
        try:
            proc.stdin.write(input_text)
            proc.stdin.close()
        except OSError:
            pass


class ControlCenter:
    def __init__(self, app):
        self.app = app
        self.state = status.empty_status()
        self.bar_widgets: list[dict] = []
        self.active = False
        self.monitor_name: str | None = None
        self.page = PAGE_HOME
        self.panel_box: Gtk.Box | None = None
        self.panel_signature: tuple | None = None
        self.last_action = 0.0
        self._pending: dict[str, int] = {}
        self._pending_values: dict[str, object] = {}

    # ------------------------------------------------------------------
    # Bar indicator
    # ------------------------------------------------------------------

    @staticmethod
    def _bar_icon(text: str, *classes: str) -> Gtk.Label:
        label = Gtk.Label(label=text)
        for name in ("peel-cc-bar-icon", *classes):
            label.add_css_class(name)
        label.set_valign(Gtk.Align.CENTER)
        return label

    def build_bar(self, monitor_name: str) -> Gtk.Widget:
        button = Gtk.Button()
        button.add_css_class("peel-pill")
        button.add_css_class("peel-cc-bar")
        button.set_focus_on_click(False)
        button.set_tooltip_text("Quick Settings")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        row.set_valign(Gtk.Align.CENTER)
        wifi = self._bar_icon("󰤭", "wifi")
        bt = self._bar_icon("󰂲", "bt")
        vol = self._bar_icon("󰕿", "vol")
        battery = self._bar_icon("󰂑", "battery")
        profile = self._bar_icon("󰾅", "profile")
        notif = self._bar_icon("", "notif")
        count = Gtk.Label(label="")
        count.add_css_class("peel-cc-bar-count")
        count.set_valign(Gtk.Align.CENTER)
        chevron = Gtk.Label(label="󰅂")
        chevron.add_css_class("peel-cc-bar-chevron")
        chevron.set_valign(Gtk.Align.CENTER)
        for widget in (
            wifi,
            bt,
            vol,
            battery,
            profile,
            notif,
            count,
            chevron,
        ):
            row.append(widget)
        button.set_child(row)

        entry = {
            "monitor": monitor_name,
            "button": button,
            "wifi": wifi,
            "bt": bt,
            "vol": vol,
            "battery": battery,
            "profile": profile,
            "notif": notif,
            "count": count,
        }

        button.connect(
            "clicked",
            lambda _button, monitor=monitor_name, anchor=button: self.toggle(
                monitor, anchor
            ),
        )
        self.app._on_click(
            button,
            lambda monitor=monitor_name, anchor=button: self.open(
                monitor, anchor, force=True
            ),
            button=3,
        )
        self.app._on_click(button, self._toggle_mute, button=2)
        self.app._on_scroll(button, self._volume_scroll)
        self.bar_widgets.append(entry)
        self._apply_bar_entry(entry, self.state)
        return button

    def _apply_bar_entry(self, entry: dict, state: dict) -> None:
        wifi = state.get("wifi") or {}
        bt = state.get("bluetooth") or {}
        audio = state.get("audio") or {}
        battery = state.get("battery") or {}
        profile = state.get("profile") or {}
        swaync = state.get("swaync") or {}

        wifi_label = entry.get("wifi")
        if wifi_label is not None:
            wifi_label.set_label(str(wifi.get("icon") or "󰤭"))
            self._replace_state_classes(
                wifi_label,
                {
                    "active": bool(wifi.get("connected") and wifi.get("enabled")),
                    "on": bool(wifi.get("enabled") and not wifi.get("connected")),
                    "off": not bool(wifi.get("enabled")),
                },
            )
        bt_label = entry.get("bt")
        if bt_label is not None:
            bt_label.set_label(str(bt.get("icon") or "󰂲"))
            self._replace_state_classes(
                bt_label,
                {
                    "active": bool(bt.get("connected") and bt.get("enabled")),
                    "on": bool(bt.get("enabled") and not bt.get("connected")),
                    "off": not bool(bt.get("enabled")),
                },
            )
        vol_label = entry.get("vol")
        if vol_label is not None:
            muted = bool(audio.get("is_muted"))
            vol_label.set_label(str(audio.get("icon") or "󰕿"))
            self._replace_state_classes(vol_label, {"muted": muted})
            vol_label.set_tooltip_text(
                f"{'Muted' if muted else str(audio.get('volume', 0)) + '%'}"
                f"  •  {audio.get('active_sink', 'Unknown')}"
            )
        battery_label = entry.get("battery")
        if battery_label is not None:
            battery_label.set_label(str(battery.get("icon") or "󰂑"))
            self._replace_state_classes(
                battery_label,
                {
                    state: str(battery.get("state") or "unknown") == state
                    for state in (
                        "charging",
                        "full",
                        "connected",
                        "discharging",
                        "low",
                        "critical",
                        "unknown",
                    )
                },
            )
            battery_label.set_tooltip_text(
                f"{battery.get('capacity', 0)}%  •  "
                f"{battery.get('label', 'Unknown')}  •  "
                f"{profile.get('active', 'balanced')}"
            )
        profile_label = entry.get("profile")
        if profile_label is not None:
            active_profile = str(profile.get("active") or "balanced")
            profile_label.set_label(str(profile.get("icon") or "󰾅"))
            for name in ("performance", "balanced", "power-saver"):
                profile_label.remove_css_class(name)
            profile_label.add_css_class(active_profile)
        notif_label = entry.get("notif")
        if notif_label is not None:
            dnd = bool(swaync.get("dnd"))
            count = int(swaync.get("count") or 0)
            notif_label.set_label(str(swaync.get("icon") or ""))
            self._replace_state_classes(
                notif_label,
                {"muted": dnd, "unread": (not dnd and count > 0)},
            )
            notif_label.set_tooltip_text(str(swaync.get("tooltip") or ""))
        count_label = entry.get("count")
        if count_label is not None:
            count = int(swaync.get("count") or 0)
            count_label.set_label(str(count) if count > 0 else "")
            count_label.set_visible(count > 0)

    @staticmethod
    def _replace_state_classes(widget: Gtk.Widget, states: dict[str, bool]) -> None:
        for name, enabled in states.items():
            if enabled:
                widget.add_css_class(name)
            else:
                widget.remove_css_class(name)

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
        self._render_panel()

    def _render_after_action(self) -> None:
        if not self.active:
            return
        if time.monotonic() - self.last_action < 0.5:
            self._defer("render", 600, self._render_after_action)
            return
        self._render_panel(force=True)

    # ------------------------------------------------------------------
    # Popup lifecycle
    # ------------------------------------------------------------------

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

    # ------------------------------------------------------------------
    # Small widget helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _label(
        text: str,
        *classes: str,
        xalign: float | None = None,
        max_chars: int | None = None,
        ellipsize: bool = True,
        wrap: bool = False,
        hexpand: bool = False,
    ) -> Gtk.Label:
        label = Gtk.Label(label=str(text))
        if xalign is not None:
            label.set_xalign(xalign)
        if max_chars is not None:
            label.set_max_width_chars(max_chars)
        if ellipsize:
            label.set_ellipsize(Pango.EllipsizeMode.END)
        if wrap:
            label.set_wrap(True)
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        if hexpand:
            label.set_hexpand(True)
        for name in classes:
            label.add_css_class(name)
        return label

    def _button(
        self,
        *classes: str,
        tooltip: str | None = None,
    ) -> Gtk.Button:
        button = Gtk.Button()
        button.add_css_class("peel-cc-button")
        for name in classes:
            if name:
                button.add_css_class(name)
        button.set_focus_on_click(False)
        if tooltip:
            button.set_tooltip_text(tooltip)
        return button

    @staticmethod
    def _clear_box(box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            box.remove(child)
            child = next_child

    def _scroll(self, child: Gtk.Widget, max_height: int) -> Gtk.ScrolledWindow:
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(max_height)
        scroller.add_css_class("peel-cc-scroll")
        scroller.set_child(child)
        return scroller

    def _empty(self, text: str) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add_css_class("peel-cc-empty")
        label = self._label(text, xalign=0.5, ellipsize=False)
        box.append(label)
        return box

    def _section(self, text: str) -> Gtk.Label:
        return self._label(text, "peel-cc-section", xalign=0.0)

    def _toggle_button(
        self,
        active: bool,
        on_click,
        *,
        on_text: str = "ON",
        off_text: str = "OFF",
    ) -> Gtk.Button:
        button = self._button("peel-cc-toggle")
        if active:
            button.add_css_class("active")
        button.set_child(
            self._label(on_text if active else off_text, "peel-cc-toggle-label")
        )
        button.connect("clicked", lambda *_args: on_click())
        return button

    def _control_row(self, title: str, active: bool, on_click) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.add_css_class("peel-cc-control")
        row.set_valign(Gtk.Align.CENTER)
        label = self._label(title, "peel-cc-control-label", xalign=0.0, hexpand=True)
        row.append(label)
        row.append(self._toggle_button(active, on_click))
        return row

    def _page_header(self, icon: str, title: str, subtitle: str = "") -> Gtk.Widget:
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("peel-cc-page-header")
        back = self._button("peel-cc-icon-button", "peel-cc-back", tooltip="Back")
        back.set_child(self._label("󰁍", "peel-cc-back-icon"))
        back.connect("clicked", lambda *_args: self.set_page(PAGE_HOME))
        header.append(back)
        header.append(
            self._label(icon, "peel-cc-page-icon", ellipsize=False)
        )
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        titles.set_hexpand(True)
        titles.set_valign(Gtk.Align.CENTER)
        titles.append(
            self._label(title, "peel-cc-page-title", xalign=0.0)
        )
        if subtitle:
            titles.append(
                self._label(
                    subtitle,
                    "peel-cc-page-sub",
                    xalign=0.0,
                    max_chars=34,
                )
            )
        header.append(titles)
        return header

    def set_page(self, page: int) -> None:
        self.page = page
        self.panel_signature = None
        if self.app.status_monitor is not None:
            self.app.status_monitor.refresh()
        self._render_panel(force=True)

    def _action(self, args: list[str], *, input_text: str | None = None) -> None:
        spawn(args, input_text=input_text)
        self._after_action()

    def _copy_text(self, text: str) -> None:
        text = str(text or "").strip()
        if not text:
            return
        if shutil.which("clip-copy"):
            spawn(["clip-copy"], input_text=text + "\n")
            return
        try:
            display = Gdk.Display.get_default()
            if display is not None:
                display.get_clipboard().set(text)
        except Exception:  # noqa: BLE001 - clipboard is best effort
            pass

    # ------------------------------------------------------------------
    # Action rows / tiles
    # ------------------------------------------------------------------

    def _action_row(
        self,
        icon: str,
        title: str,
        subtitle: str,
        on_click,
        *,
        active: bool = False,
        tooltip: str | None = None,
        extra_class: str | None = None,
    ) -> Gtk.Button:
        button = self._button("peel-cc-row", tooltip=tooltip)
        if active:
            button.add_css_class("active")
        if extra_class:
            button.add_css_class(extra_class)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.set_valign(Gtk.Align.CENTER)
        row.append(self._label(icon, "peel-cc-row-icon", ellipsize=False))
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        meta.set_hexpand(True)
        meta.append(self._label(title, "peel-cc-row-label", xalign=0.0))
        if subtitle:
            meta.append(
                self._label(
                    subtitle,
                    "peel-cc-row-sub",
                    xalign=0.0,
                    max_chars=36,
                )
            )
        row.append(meta)
        row.append(self._label("󰅂", "peel-cc-row-arrow", ellipsize=False))
        button.set_child(row)
        button.connect("clicked", lambda *_args: on_click())
        return button

    def _tile(
        self,
        icon: str,
        title: str,
        subtitle: str,
        accent: str,
        state_class: str,
        on_click,
        *,
        on_right=None,
        on_scroll=None,
    ) -> Gtk.Button:
        button = self._button("peel-cc-tile", accent)
        if state_class:
            button.add_css_class(state_class)
        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        body.set_valign(Gtk.Align.CENTER)
        body.append(
            self._label(icon, "peel-cc-tile-icon", ellipsize=False)
        )
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        meta.set_hexpand(True)
        meta.append(self._label(title, "peel-cc-tile-title", xalign=0.0))
        meta.append(
            self._label(
                subtitle,
                "peel-cc-tile-sub",
                xalign=0.0,
                max_chars=18,
            )
        )
        body.append(meta)
        button.set_child(body)
        button.connect("clicked", lambda *_args: on_click())
        if on_right is not None:
            self.app._on_click(button, on_right, button=3)
        if on_scroll is not None:
            self.app._on_scroll(button, on_scroll)
        return button

    def _list_button(
        self,
        icon: str,
        name: str,
        meta: str,
        on_click,
        *,
        active: bool = False,
        trailing: str = "",
        tooltip: str | None = None,
    ) -> Gtk.Button:
        button = self._button("peel-cc-list-item", tooltip=tooltip)
        if active:
            button.add_css_class("active")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_valign(Gtk.Align.CENTER)
        row.append(self._label(icon, "peel-cc-list-icon", ellipsize=False))
        row.append(
            self._label(
                name,
                "peel-cc-list-name",
                xalign=0.0,
                hexpand=True,
                max_chars=26,
            )
        )
        if meta:
            row.append(
                self._label(
                    meta,
                    "peel-cc-list-meta",
                    ellipsize=False,
                )
            )
        if trailing:
            row.append(
                self._label(
                    trailing,
                    "peel-cc-list-check",
                    ellipsize=False,
                )
            )
        button.set_child(row)
        button.connect("clicked", lambda *_args: on_click())
        return button

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _signature(self) -> tuple:
        try:
            payload = json.dumps(self.state, sort_keys=True, default=str)
        except (TypeError, ValueError):
            payload = repr(self.state)
        minute = time.strftime("%H:%M") if self.page == PAGE_HOME else ""
        return (self.page, minute, payload)

    def _render_panel(self, *, force: bool = False) -> None:
        if not self.active or self.panel_box is None:
            return
        signature = self._signature()
        if not force and signature == self.panel_signature:
            return
        self.panel_signature = signature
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

    def _page(self, *classes: str) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for name in ("peel-cc-page", *classes):
            box.add_css_class(name)
        return box

    def _home_page(self) -> Gtk.Widget:
        wifi = self.state.get("wifi") or {}
        bt = self.state.get("bluetooth") or {}
        audio = self.state.get("audio") or {}
        brightness = self.state.get("brightness") or {}
        battery = self.state.get("battery") or {}
        profile = self.state.get("profile") or {}
        swaync = self.state.get("swaync") or {}

        box = self._page("peel-cc-home")

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hero.add_css_class("peel-cc-hero")
        now = time.localtime()
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        titles.set_hexpand(True)
        titles.append(
            self._label(time.strftime("%H:%M", now), "peel-cc-hero-time", xalign=0.0, ellipsize=False)
        )
        titles.append(
            self._label(
                time.strftime("%A, %b %d", now),
                "peel-cc-hero-date",
                xalign=0.0,
                ellipsize=False,
            )
        )
        hero.append(titles)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        buttons.add_css_class("peel-cc-header-buttons")
        notif_button = self._button(
            "peel-cc-header-button",
            tooltip=str(swaync.get("tooltip") or "Notifications"),
        )
        notif_button.set_child(
            self._label(str(swaync.get("icon") or ""), "peel-cc-header-icon")
        )
        notif_button.connect(
            "clicked", lambda *_args: self.set_page(PAGE_NOTIFICATIONS)
        )
        buttons.append(notif_button)
        settings_button = self._button(
            "peel-cc-header-button", tooltip="Open Peel Settings"
        )
        settings_button.set_child(
            self._label("", "peel-cc-header-icon")
        )
        settings_button.connect(
            "clicked",
            lambda *_args: spawn(["peel-settings"]),
        )
        buttons.append(settings_button)
        power_button = self._button(
            "peel-cc-header-button", tooltip="Power"
        )
        power_button.set_child(
            self._label("󰐥", "peel-cc-header-icon")
        )
        power_button.connect(
            "clicked", lambda *_args: self.set_page(PAGE_POWER)
        )
        buttons.append(power_button)
        hero.append(buttons)
        box.append(hero)

        grid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        grid.add_css_class("peel-cc-grid")

        def tile_row(*tiles: Gtk.Widget) -> Gtk.Box:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.set_homogeneous(True)
            row.add_css_class("peel-cc-grid-row")
            for tile in tiles:
                row.append(tile)
            return row

        wifi_state = (
            "active"
            if wifi.get("enabled") and wifi.get("connected")
            else ("on" if wifi.get("enabled") else "off")
        )
        wifi_sub = (
            str(wifi.get("ssid") or "Connected")
            if wifi.get("connected")
            else ("Not connected" if wifi.get("enabled") else "Off")
        )
        grid.append(
            tile_row(
                self._tile(
                    str(wifi.get("icon") or "󰤭"),
                    "Wi-Fi",
                    wifi_sub,
                    "wifi",
                    wifi_state,
                    lambda: self.set_page(PAGE_WIFI),
                    on_right=self._toggle_wifi,
                ),
                self._tile(
                    str(bt.get("icon") or "󰂲"),
                    "Bluetooth",
                    (
                        str(bt.get("connected_name") or "Connected")
                        if bt.get("connected")
                        else (
                            "Scanning..." if bt.get("discovering") else "On"
                        ) if bt.get("enabled") else "Off"
                    ),
                    "bt",
                    (
                        "active"
                        if bt.get("enabled") and bt.get("connected")
                        else ("on" if bt.get("enabled") else "off")
                    ),
                    lambda: self.set_page(PAGE_BLUETOOTH),
                    on_right=self._toggle_bluetooth,
                ),
            )
        )
        grid.append(
            tile_row(
                self._tile(
                    str(audio.get("icon") or "󰕿"),
                    "Sound",
                    f"{'Muted' if audio.get('is_muted') else str(audio.get('volume', 0)) + '%'}"
                    f" • {audio.get('active_sink', 'Unknown')}",
                    "sound",
                    "off" if audio.get("is_muted") else "on",
                    lambda: self.set_page(PAGE_SOUND),
                    on_right=self._toggle_mute,
                    on_scroll=self._volume_scroll,
                ),
                self._tile(
                    str(brightness.get("icon") or "󰃠"),
                    "Brightness",
                    f"{brightness.get('pct', 100)}%",
                    "brightness",
                    "on",
                    lambda: self.set_page(PAGE_BRIGHTNESS),
                    on_scroll=self._brightness_scroll,
                ),
            )
        )
        grid.append(
            tile_row(
                self._tile(
                    str(battery.get("icon") or "󰂑"),
                    "Battery",
                    f"{battery.get('capacity', 0)}% • {profile.get('active', 'balanced')}",
                    "battery",
                    str(battery.get("state") or "unknown"),
                    lambda: self.set_page(PAGE_BATTERY),
                ),
                self._tile(
                    str(swaync.get("icon") or ""),
                    "Notifications",
                    (
                        "Do Not Disturb"
                        if swaync.get("dnd")
                        else f"{int(swaync.get('count') or 0)} unread"
                    ),
                    "notifications",
                    (
                        "active"
                        if swaync.get("dnd")
                        else ("on" if int(swaync.get("count") or 0) > 0 else "off")
                    ),
                    lambda: self.set_page(PAGE_NOTIFICATIONS),
                    on_right=self._toggle_dnd,
                ),
            )
        )
        box.append(grid)
        mpris = self._mpris_card()
        if mpris is not None:
            box.append(mpris)
        return box

    def _mpris_art(self, mpris: dict) -> Gtk.Widget:
        art_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        art_box.add_css_class("peel-cc-mpris-art")
        art_box.set_valign(Gtk.Align.CENTER)
        path = str(mpris.get("art") or "")
        overlay = Gtk.Overlay()
        overlay.set_size_request(44, 44)
        overlay.set_halign(Gtk.Align.START)
        overlay.set_valign(Gtk.Align.CENTER)
        overlay.set_overflow(Gtk.Overflow.HIDDEN)
        if path:
            try:
                # Gtk.Picture reports the full image dimensions as its natural
                # width (a 640px album cover), which would blow up the popup
                # layout.  Gtk.Image with pixel_size measures exactly 44x44.
                image = Gtk.Image.new_from_file(path)
                image.set_pixel_size(44)
                image.add_css_class("peel-cc-mpris-art-img")
                overlay.set_child(image)
            except Exception:  # noqa: BLE001
                overlay.set_child(
                    self._label("󰎈", "peel-cc-mpris-art-fallback")
                )
        else:
            overlay.set_child(
                self._label("󰎈", "peel-cc-mpris-art-fallback")
            )
        badge = self._label(
            str(mpris.get("player_icon") or ""),
            "peel-cc-mpris-player-icon",
            ellipsize=False,
        )
        badge.add_css_class("peel-cc-mpris-player-badge")
        badge.set_halign(Gtk.Align.END)
        badge.set_valign(Gtk.Align.END)
        overlay.add_overlay(badge)
        art_box.append(overlay)
        return art_box

    def _mpris_button(self, icon: str, tooltip: str, on_click, *extra: str) -> Gtk.Button:
        button = self._button("peel-cc-mpris-button", *extra, tooltip=tooltip)
        inner = self._label(icon, "peel-cc-mpris-button-label")
        inner.add_css_class("peel-cc-mpris-button-inner")
        button.set_child(inner)
        button.connect("clicked", lambda *_args: on_click())
        return button

    def _mpris_card(self) -> Gtk.Widget | None:
        mpris = self.state.get("mpris") or {}
        if not mpris.get("visible"):
            return None
        player = str(mpris.get("player") or "")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.add_css_class("peel-cc-mpris")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.set_valign(Gtk.Align.CENTER)
        row.append(self._mpris_art(mpris))
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        meta.set_hexpand(True)
        meta.set_valign(Gtk.Align.CENTER)
        meta.append(
            self._label(
                str(mpris.get("title") or ""),
                "peel-cc-mpris-title",
                xalign=0.0,
                max_chars=26,
            )
        )
        if mpris.get("artist"):
            meta.append(
                self._label(
                    str(mpris.get("artist") or ""),
                    "peel-cc-mpris-artist",
                    xalign=0.0,
                    max_chars=26,
                )
            )
        row.append(meta)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        controls.set_valign(Gtk.Align.CENTER)
        controls.append(
            self._mpris_button(
                "󰒮",
                "Previous",
                lambda: self._player_action(player, "previous"),
            )
        )
        playing = mpris.get("status") == "playing"
        controls.append(
            self._mpris_button(
                "󰏤" if playing else "󰐊",
                "Pause" if playing else "Play",
                lambda: self._player_action(player, "play-pause"),
                "play",
            )
        )
        controls.append(
            self._mpris_button(
                "󰒭",
                "Next",
                lambda: self._player_action(player, "next"),
            )
        )
        row.append(controls)
        box.append(row)

        position = float(mpris.get("position") or 0.0)
        length = float(mpris.get("length") or 0.0)
        seek = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL,
            0.0,
            max(1.0, length),
            1.0,
        )
        seek.add_css_class("peel-cc-scale")
        seek.add_css_class("peel-cc-mpris-seek")
        seek.set_draw_value(False)
        seek.set_hexpand(True)
        seek.set_value(min(max(0.0, position), max(1.0, length)))
        seek.set_sensitive(bool(mpris.get("can_seek")))
        seek.connect(
            "change-value",
            lambda _scale, _scroll, value, p=player: self._queue_seek(p, value),
        )
        box.append(seek)

        times = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        times.add_css_class("peel-cc-mpris-times")
        times.append(
            self._label(
                str(mpris.get("position_text") or "0:00"),
                "peel-cc-mpris-time",
                ellipsize=False,
            )
        )
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        times.append(spacer)
        times.append(
            self._label(
                str(mpris.get("length_text") or "0:00"),
                "peel-cc-mpris-time",
                ellipsize=False,
            )
        )
        box.append(times)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        footer.set_valign(Gtk.Align.CENTER)
        shuffle = self._mpris_button(
            "󰒝",
            "Shuffle",
            lambda: self._player_action(player, "shuffle", "Toggle"),
            "mode",
            *("active" if mpris.get("shuffle") else "",),
        )
        footer.append(shuffle)
        center = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        center.set_hexpand(True)
        center.set_halign(Gtk.Align.CENTER)
        players = mpris.get("players") or []
        if len(players) > 1:
            for item in players:
                dot = self._button("peel-cc-mpris-dot")
                if item.get("active"):
                    dot.add_css_class("active")
                dot.set_tooltip_text(
                    str(item.get("label") or item.get("player") or "")
                )
                dot.connect(
                    "clicked",
                    lambda _button, name=str(item.get("player") or ""): self._select_player(name),
                )
                center.append(dot)
        footer.append(center)
        loop = str(mpris.get("loop") or "None")
        loop_button = self._mpris_button(
            "󰑘" if loop == "Track" else "󰑖",
            (
                "Repeat track"
                if loop == "Track"
                else ("Repeat playlist" if loop == "Playlist" else "Repeat off")
            ),
            lambda: self._cycle_loop(player, loop),
            "mode",
            *("active" if loop != "None" else "",),
        )
        footer.append(loop_button)
        box.append(footer)
        return box

    # ------------------------------------------------------------------
    # Detail pages
    # ------------------------------------------------------------------

    def _wifi_page(self) -> Gtk.Widget:
        wifi = self.state.get("wifi") or {}
        enabled = bool(wifi.get("enabled"))
        connected = bool(wifi.get("connected"))
        box = self._page()
        box.append(
            self._page_header(
                str(wifi.get("icon") or "󰤭"),
                "Wi-Fi",
                (
                    str(wifi.get("ssid") or "Connected")
                    if connected
                    else ("On" if enabled else "Disabled")
                ),
            )
        )
        box.append(
            self._control_row("Wireless", enabled, self._toggle_wifi)
        )
        if connected:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
            card.add_css_class("peel-cc-detail-card")
            card.append(
                self._stat_row("Network", str(wifi.get("ssid") or ""))
            )
            ip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            ip_row.append(self._label("IP address", "peel-cc-k", ellipsize=False))
            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            ip_row.append(spacer)
            ip_value = self._label(
                str(wifi.get("ip") or "N/A"), "peel-cc-v", ellipsize=False
            )
            ip_row.append(ip_value)
            copy = self._button("peel-cc-copy", tooltip="Copy IP address")
            copy.set_child(self._label("󰆏"))
            copy.connect(
                "clicked",
                lambda *_args, value=str(wifi.get("ip") or ""): self._copy_text(value),
            )
            ip_row.append(copy)
            card.append(ip_row)
            card.append(
                self._stat_row(
                    "Signal",
                    f"{wifi.get('signal', 0)}%  •  {wifi.get('icon', '')}",
                )
            )
            box.append(card)
        if enabled:
            box.append(self._section("Nearby networks"))
            networks = wifi.get("networks") or []
            if networks:
                listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                for net in networks:
                    ssid = str(net.get("ssid") or "")
                    if not ssid:
                        continue
                    security = str(net.get("security") or "Open")
                    listing.append(
                        self._list_button(
                            str(net.get("icon") or "󰤯"),
                            ssid,
                            f"{'󰿆' if security == 'Open' else '󰌾'}  {net.get('signal', 0)}%",
                            lambda name=ssid: self._connect_wifi(name),
                            active=bool(net.get("active")),
                            tooltip=f"Connect to {ssid}",
                        )
                    )
                box.append(self._scroll(listing, 250))
            else:
                box.append(self._empty("No networks found"))
        else:
            box.append(self._empty("Wi-Fi is turned off"))
        return box

    def _stat_row(self, key: str, value: str) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.add_css_class("peel-cc-stat-row")
        row.append(self._label(key, "peel-cc-k", ellipsize=False))
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        row.append(spacer)
        row.append(
            self._label(value, "peel-cc-v", ellipsize=False)
        )
        return row

    def _bluetooth_page(self) -> Gtk.Widget:
        bt = self.state.get("bluetooth") or {}
        enabled = bool(bt.get("enabled"))
        discovering = bool(bt.get("discovering"))
        box = self._page()
        box.append(
            self._page_header(
                str(bt.get("icon") or "󰂲"),
                "Bluetooth",
                (
                    str(bt.get("connected_name") or "Connected")
                    if bt.get("connected")
                    else (
                        "Scanning..." if discovering else "On"
                    ) if enabled else "Disabled"
                ),
            )
        )
        box.append(
            self._control_row("Bluetooth", enabled, self._toggle_bluetooth)
        )
        box.append(
            self._action_row(
                "󰂰" if discovering else "󰂱",
                "Scan for devices",
                "Scanning..." if discovering else "Tap to discover",
                self._toggle_scan,
                active=discovering,
            )
        )
        box.append(
            self._action_row(
                "󰂳",
                "Bluetoothctl",
                "Open bluetoothctl in a terminal",
                self._open_bluetoothctl,
            )
        )
        if enabled:
            box.append(self._section("Paired devices"))
            devices = bt.get("devices") or []
            if devices:
                listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                for device in devices:
                    listing.append(self._bluetooth_row(device))
                box.append(self._scroll(listing, 230))
            else:
                box.append(self._empty("No paired devices"))
        else:
            box.append(self._empty("Bluetooth is turned off"))
        return box

    def _bluetooth_row(self, device: dict) -> Gtk.Widget:
        mac = str(device.get("mac") or "")
        connected = bool(device.get("connected"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        row.add_css_class("peel-cc-bt-item")
        if connected:
            row.add_css_class("connected")
        main = self._button(
            "peel-cc-bt-main",
            tooltip="Disconnect" if connected else "Connect",
        )
        main.set_hexpand(True)
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        inner.set_valign(Gtk.Align.CENTER)
        inner.append(
            self._label(str(device.get("icon") or "󰂱"), "peel-cc-list-icon", ellipsize=False)
        )
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        meta.set_hexpand(True)
        meta.append(
            self._label(
                str(device.get("name") or mac),
                "peel-cc-list-name",
                xalign=0.0,
                max_chars=20,
            )
        )
        meta.append(
            self._label(mac, "peel-cc-list-meta", xalign=0.0, ellipsize=False)
        )
        inner.append(meta)
        main.set_child(inner)
        main.connect(
            "clicked",
            lambda *_args, address=mac, on=connected: self._bluetooth_power_device(
                address, on
            ),
        )
        row.append(main)
        battery = str(device.get("battery") or "")
        if battery:
            row.append(
                self._label(battery, "peel-cc-list-signal", ellipsize=False)
            )
        trusted = bool(device.get("trusted"))
        trust = self._button(
            "peel-cc-mini-button",
            *("trusted" if trusted else "",),
            tooltip="Trusted (click to untrust)" if trusted else "Untrusted (click to trust)",
        )
        trust.set_child(
            self._label("󰌾" if trusted else "󰂺", "peel-cc-mini-inner")
        )
        trust.connect(
            "clicked",
            lambda *_args, address=mac, on=trusted: self._action(
                ["bluetoothctl", "untrust" if on else "trust", address]
            ),
        )
        row.append(trust)
        remove = self._button(
            "peel-cc-mini-button",
            "remove",
            tooltip="Remove device",
        )
        remove.set_child(self._label("󰆴", "peel-cc-mini-inner"))
        remove.connect(
            "clicked",
            lambda *_args, address=mac: self._action(
                ["bluetoothctl", "remove", address]
            ),
        )
        row.append(remove)
        connect_button = self._button(
            "peel-cc-mini-button",
            "connect",
            *("connected" if connected else "",),
            tooltip="Disconnect" if connected else "Connect",
        )
        connect_button.set_child(
            self._label("󰄬" if connected else "󰌷", "peel-cc-mini-inner")
        )
        connect_button.connect(
            "clicked",
            lambda *_args, address=mac, on=connected: self._bluetooth_power_device(
                address, on
            ),
        )
        row.append(connect_button)
        return row

    def _sound_page(self) -> Gtk.Widget:
        audio = self.state.get("audio") or {}
        muted = bool(audio.get("is_muted"))
        volume = int(audio.get("volume") or 0)
        box = self._page()
        box.append(
            self._page_header(
                str(audio.get("icon") or "󰕿"),
                "Sound",
                str(audio.get("active_sink") or "Unknown"),
            )
        )
        mpris = self._mpris_card()
        if mpris is not None:
            box.append(mpris)

        slider = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        slider.add_css_class("peel-cc-slider-block")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.append(
            self._label("Volume", "peel-cc-control-label", xalign=0.0, hexpand=True)
        )
        header.append(
            self._label(
                "Muted" if muted else f"{volume}%",
                "peel-cc-slider-value",
                ellipsize=False,
            )
        )
        slider.append(header)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 5)
        scale.add_css_class("peel-cc-scale")
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.set_value(max(0, min(150, volume)))
        scale.connect(
            "change-value",
            lambda _scale, _scroll, value: self._queue_volume(value),
        )
        slider.append(scale)
        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        foot.add_css_class("peel-cc-slider-foot")
        foot.append(self._label("0%", ellipsize=False))
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        foot.append(spacer)
        foot.append(self._label("150%", ellipsize=False))
        slider.append(foot)
        box.append(slider)

        box.append(
            self._action_row(
                "󰝟" if muted else "󰕾",
                "Unmute" if muted else "Mute",
                "Toggle output mute",
                self._toggle_mute,
            )
        )
        box.append(self._section("Output device"))
        sinks = audio.get("sinks") or []
        if sinks:
            listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            for sink in sinks:
                sink_id = str(sink.get("id") or "")
                default = bool(sink.get("is_default"))
                listing.append(
                    self._list_button(
                        "󰋋" if default else "󰓃",
                        str(sink.get("description") or sink_id),
                        "",
                        lambda target=sink_id: self._set_sink(target),
                        active=default,
                        trailing="󰄬" if default else "",
                        tooltip=f"Use {sink.get('description', sink_id)}",
                    )
                )
            box.append(self._scroll(listing, 200))
        else:
            box.append(self._empty("No output devices"))
        return box

    def _brightness_page(self) -> Gtk.Widget:
        brightness = self.state.get("brightness") or {}
        pct = max(1, min(100, int(brightness.get("pct") or 0)))
        box = self._page()
        box.append(
            self._page_header(
                str(brightness.get("icon") or "󰃠"),
                "Brightness",
                "Backlight level",
            )
        )
        slider = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        slider.add_css_class("peel-cc-slider-block")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.append(
            self._label("Screen", "peel-cc-control-label", xalign=0.0, hexpand=True)
        )
        header.append(
            self._label(
                f"{pct}%", "peel-cc-slider-value", ellipsize=False
            )
        )
        slider.append(header)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 100, 1)
        scale.add_css_class("peel-cc-scale")
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.set_value(pct)
        scale.connect(
            "change-value",
            lambda _scale, _scroll, value: self._queue_brightness(value),
        )
        slider.append(scale)
        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        foot.add_css_class("peel-cc-slider-foot")
        foot.append(self._label("1%", ellipsize=False))
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        foot.append(spacer)
        foot.append(self._label("100%", ellipsize=False))
        slider.append(foot)
        box.append(slider)

        chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        chips.set_homogeneous(True)
        chips.add_css_class("peel-cc-chip-row")
        for value in (25, 50, 75, 100):
            chip = self._button("peel-cc-chip")
            chip.set_child(self._label(f"{value}%", "peel-cc-chip-label"))
            chip.connect(
                "clicked",
                lambda *_args, v=value: self._action(
                    ["brightnessctl", "set", f"{v}%"]
                ),
            )
            chips.append(chip)
        box.append(chips)
        return box

    def _battery_page(self) -> Gtk.Widget:
        battery = self.state.get("battery") or {}
        profile = self.state.get("profile") or {}
        state_name = str(battery.get("state") or "unknown")
        box = self._page()
        box.append(
            self._page_header(
                str(profile.get("icon") or "󰾅"),
                "Battery",
                f"{battery.get('label', 'Unknown')}  •  {profile.get('active', 'balanced')}",
            )
        )
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        hero.add_css_class("peel-cc-battery-hero")
        hero.add_css_class(state_name)
        icon = self._label(
            str(battery.get("icon") or "󰂑"),
            "peel-cc-battery-icon",
            state_name,
            ellipsize=False,
        )
        hero.append(icon)
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        meta.set_hexpand(True)
        meta.append(
            self._label(
                f"{battery.get('capacity', 0)}%",
                "peel-cc-battery-big",
                xalign=0.0,
                ellipsize=False,
            )
        )
        meta.append(
            self._label(
                str(battery.get("label") or "Unknown"),
                "peel-cc-battery-sub",
                xalign=0.0,
            )
        )
        hero.append(meta)
        box.append(hero)

        box.append(self._section("Power profile"))
        profiles = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        profiles.set_homogeneous(True)
        profiles.add_css_class("peel-cc-power-profiles")
        active_profile = str(profile.get("active") or "balanced")
        for item in profile.get("profiles") or []:
            pid = str(item.get("id") or "")
            button = self._button("peel-cc-list-item", pid)
            if pid == active_profile:
                button.add_css_class("active")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
            row.set_valign(Gtk.Align.CENTER)
            row.set_halign(Gtk.Align.CENTER)
            row.append(
                self._label(str(item.get("icon") or ""), "peel-cc-list-icon", ellipsize=False)
            )
            row.append(
                self._label(str(item.get("name") or pid), "peel-cc-list-name")
            )
            button.set_child(row)
            button.connect(
                "clicked",
                lambda *_args, target=pid: self._action(
                    ["powerprofilesctl", "set", target]
                ),
            )
            profiles.append(button)
        box.append(profiles)
        return box

    def _notifications_page(self) -> Gtk.Widget:
        swaync = self.state.get("swaync") or {}
        dnd = bool(swaync.get("dnd"))
        box = self._page()
        box.append(
            self._page_header(
                str(swaync.get("icon") or ""),
                "Notifications",
                str(swaync.get("tooltip") or ""),
            )
        )
        box.append(
            self._control_row("Do Not Disturb", dnd, self._toggle_dnd)
        )
        box.append(
            self._action_row(
                "󰂚",
                "Notification center",
                "Open the swaync panel",
                self._open_notification_center,
            )
        )
        box.append(
            self._action_row(
                "󰎟",
                "Clear all",
                "Dismiss every notification",
                self._clear_notifications,
            )
        )
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        card.add_css_class("peel-cc-notif-card")
        card.append(
            self._label(
                str(int(swaync.get("count") or 0)),
                "peel-cc-notif-count",
                xalign=0.5,
                ellipsize=False,
            )
        )
        card.append(
            self._label(
                "unread notifications",
                "peel-cc-notif-label",
                xalign=0.5,
                ellipsize=False,
            )
        )
        box.append(card)
        return box

    def _power_page(self) -> Gtk.Widget:
        box = self._page()
        box.append(self._page_header("󰐥", "Power", "Session controls"))

        def action(icon: str, label: str, variant: str, command: list[str], close: bool = True) -> Gtk.Button:
            button = self._button("peel-cc-power-action", variant)
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            inner.set_valign(Gtk.Align.CENTER)
            inner.set_halign(Gtk.Align.CENTER)
            inner.append(
                self._label(icon, "peel-cc-power-icon", ellipsize=False)
            )
            inner.append(
                self._label(label, "peel-cc-power-text", ellipsize=False)
            )
            button.set_child(inner)

            def run() -> None:
                spawn(command)
                if close:
                    self.app.popups.close()

            button.connect("clicked", lambda *_args: run())
            return button

        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row1.set_homogeneous(True)
        row1.append(action("󰌾", "Lock", "lock", ["loginctl", "lock-session"]))
        row1.append(action("󰤄", "Suspend", "suspend", ["systemctl", "suspend"]))
        row1.append(action("󰑐", "Reboot", "reboot", ["systemctl", "reboot"]))
        box.append(row1)
        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row2.set_homogeneous(True)
        row2.append(action("󰐥", "Power Off", "shutdown", ["systemctl", "poweroff"]))
        row2.append(action("󰍃", "Log Out", "logout", ["mmsg", "dispatch", "quit"]))
        box.append(row2)
        return box

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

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

    def _toggle_dnd(self) -> None:
        self._action(["swaync-client", "-d", "-sw"])

    def _open_notification_center(self) -> None:
        spawn(["swaync-client", "-t", "-sw"])
        self.app.popups.close()

    def _clear_notifications(self) -> None:
        self._action(["swaync-client", "--close-all"])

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
