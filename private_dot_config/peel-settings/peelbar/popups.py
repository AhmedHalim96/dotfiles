"""Layer-shell popups for the native GTK bar.

The eww bar opens calendar, layout-chooser and control-center windows at the
cursor with a full-screen transparent closer.  This module provides the same
model for GTK4: one overlay popup per monitor at a time, placed just below the
bar next to the widget that opened it, with an overlay closer that closes it on
outside clicks and Escape.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell  # noqa: E402

POPUP_GAP = 6
POPUP_MARGIN = 10


def build_calendar_popup() -> Gtk.Widget:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.add_css_class("peel-calendar-box")
    calendar = Gtk.Calendar()
    calendar.add_css_class("peel-calendar")
    calendar.set_show_heading(True)
    calendar.set_show_day_names(True)
    calendar.set_show_week_numbers(False)
    calendar.select_day(GLib.DateTime.new_now_local())
    box.append(calendar)
    return box


def build_layout_popup(
    active_symbol: str,
    layouts: list[dict],
    on_select,
) -> Gtk.Widget:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.add_css_class("peel-layout-popup")
    title = Gtk.Label(label="Select Tag Layout")
    title.add_css_class("peel-popup-title")
    title.set_xalign(0.0)
    box.append(title)

    if not layouts:
        empty = Gtk.Label(label="No layouts available")
        empty.add_css_class("peel-popup-empty")
        empty.set_xalign(0.0)
        box.append(empty)
        return box

    scroller = Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroller.set_propagate_natural_height(True)
    scroller.set_max_content_height(320)
    scroller.add_css_class("peel-layout-scroll")

    items = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    for item in layouts:
        symbol = str(item.get("symbol") or "")
        name = str(item.get("name") or "")
        label = str(item.get("label") or name)
        button = Gtk.Button()
        button.add_css_class("peel-layout-item")
        button.set_focus_on_click(False)
        button.set_valign(Gtk.Align.CENTER)
        if symbol and symbol == active_symbol:
            button.add_css_class("active")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        icon = Gtk.Label(label=str(item.get("icon") or ""))
        icon.add_css_class("peel-layout-item-icon")
        text = Gtk.Label(label=label)
        text.add_css_class("peel-layout-item-name")
        text.set_xalign(0.0)
        text.set_hexpand(True)
        sym = Gtk.Label(label=symbol)
        sym.add_css_class("peel-layout-item-sym")
        row.append(icon)
        row.append(text)
        row.append(sym)
        button.set_child(row)
        button.connect("clicked", lambda _button, layout=name: on_select(layout))
        items.append(button)
    scroller.set_child(items)
    box.append(scroller)
    return box


class PopupManager:
    """Own the currently visible overlay popup and its outside-click closer."""

    def __init__(self, app):
        self.app = app
        self.kind: str | None = None
        self.monitor_name: str | None = None
        self.window: Gtk.Window | None = None
        self.closer: Gtk.Window | None = None
        self.on_close = None

    @property
    def is_open(self) -> bool:
        return self.window is not None

    def is_open_for(self, kind: str, monitor_name: str | None = None) -> bool:
        if not self.is_open or self.kind != kind:
            return False
        return monitor_name is None or self.monitor_name == monitor_name

    def open(
        self,
        kind: str,
        monitor_name: str,
        anchor_widget: Gtk.Widget | None,
        builder,
        width: int,
        *,
        on_close=None,
        toggle: bool = True,
    ) -> None:
        if toggle and self.is_open_for(kind, monitor_name):
            self.close()
            return
        self.close()
        notifications_ui = getattr(self.app, "notifications_ui", None)
        if notifications_ui is not None and notifications_ui.drawer_open:
            notifications_ui.close_drawer()

        bar_window = getattr(self.app, "monitor_windows", {}).get(monitor_name)
        if bar_window is None and getattr(self.app, "windows", None):
            bar_window = self.app.windows[0]
        gdk_monitor = getattr(self.app, "monitor_gdk", {}).get(monitor_name)
        appearance = self.app.config.get("appearance") or {}

        monitor_w = 1920.0
        if gdk_monitor is not None:
            try:
                geometry = gdk_monitor.get_geometry()
                monitor_w = float(geometry.width or 1920)
            except Exception:  # noqa: BLE001 - geometry is optional
                pass
        elif bar_window is not None:
            try:
                monitor_w = float(bar_window.get_width() or 1920)
            except Exception:  # noqa: BLE001
                pass

        width = max(180, int(width))
        if width > monitor_w - 2 * POPUP_MARGIN:
            width = max(180, int(monitor_w - 2 * POPUP_MARGIN))

        # Locate the button inside the bar surface so the popup opens directly
        # beneath it, then clamp and anchor to whichever screen edge is closer.
        anchor_x = monitor_w - POPUP_MARGIN - width
        anchor_width = float(width)
        anchor_bottom = 0.0
        if anchor_widget is not None and bar_window is not None:
            try:
                ok, bounds = anchor_widget.compute_bounds(bar_window)
                if ok:
                    anchor_x = float(bounds.origin.x)
                    anchor_width = max(1.0, float(bounds.size.width))
                    anchor_bottom = float(bounds.origin.y + bounds.size.height)
            except Exception:  # noqa: BLE001 - fall back to the right edge
                pass

        bar_height = float(appearance.get("height", 28)) + float(
            appearance.get("margin", 5)
        )
        if bar_window is not None:
            try:
                bar_height = max(bar_height, float(bar_window.get_height()))
            except Exception:  # noqa: BLE001
                pass
        bar_height = max(bar_height, anchor_bottom)
        top_margin = int(round(bar_height + POPUP_GAP))

        center_x = anchor_x + anchor_width / 2.0
        desired_x = center_x - width / 2.0
        max_x = max(float(POPUP_MARGIN), monitor_w - width - POPUP_MARGIN)
        desired_x = max(float(POPUP_MARGIN), min(desired_x, max_x))

        h_anchor = Gtk4LayerShell.Edge.LEFT
        h_margin = int(round(desired_x))
        if desired_x + width / 2.0 > monitor_w / 2.0:
            h_anchor = Gtk4LayerShell.Edge.RIGHT
            h_margin = int(round(monitor_w - desired_x - width))

        closer = self._create_closer(gdk_monitor)
        win = Gtk.Window(application=self.app)
        win.set_decorated(False)
        win.set_resizable(False)
        win.add_css_class("peel-popup-window")
        Gtk4LayerShell.init_for_window(win)
        Gtk4LayerShell.set_namespace(win, "peel-bar-popup")
        Gtk4LayerShell.set_layer(win, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_exclusive_zone(win, 0)
        Gtk4LayerShell.set_keyboard_mode(
            win, Gtk4LayerShell.KeyboardMode.EXCLUSIVE
        )
        if gdk_monitor is not None:
            try:
                Gtk4LayerShell.set_monitor(win, gdk_monitor)
            except Exception:  # noqa: BLE001
                pass
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_anchor(win, h_anchor, True)
        Gtk4LayerShell.set_margin(win, Gtk4LayerShell.Edge.TOP, top_margin)
        Gtk4LayerShell.set_margin(win, h_anchor, h_margin)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        panel.add_css_class("peel-popup-panel")
        panel.set_size_request(width, -1)
        content = builder()
        if content is not None:
            panel.append(content)
        win.set_child(panel)

        key = Gtk.EventControllerKey()
        key.connect("key-pressed", self._on_key_pressed)
        win.add_controller(key)

        self.kind = kind
        self.monitor_name = monitor_name
        self.window = win
        self.closer = closer
        self.on_close = on_close
        closer.present()
        win.present()

    def _on_key_pressed(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def _create_closer(self, gdk_monitor) -> Gtk.Window:
        win = Gtk.Window(application=self.app)
        win.set_decorated(False)
        win.set_resizable(False)
        win.add_css_class("peel-popup-closer")
        Gtk4LayerShell.init_for_window(win)
        Gtk4LayerShell.set_namespace(win, "peel-bar-popup-closer")
        Gtk4LayerShell.set_layer(win, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_exclusive_zone(win, 0)
        Gtk4LayerShell.set_keyboard_mode(win, Gtk4LayerShell.KeyboardMode.NONE)
        width, height = 1920, 1080
        if gdk_monitor is not None:
            try:
                Gtk4LayerShell.set_monitor(win, gdk_monitor)
            except Exception:  # noqa: BLE001
                pass
            try:
                geometry = gdk_monitor.get_geometry()
                width = int(geometry.width or width)
                height = int(geometry.height or height)
            except Exception:  # noqa: BLE001
                pass
        for edge in (
            Gtk4LayerShell.Edge.LEFT,
            Gtk4LayerShell.Edge.RIGHT,
            Gtk4LayerShell.Edge.TOP,
            Gtk4LayerShell.Edge.BOTTOM,
        ):
            Gtk4LayerShell.set_anchor(win, edge, True)
            Gtk4LayerShell.set_margin(win, edge, 0)
        # Layer-shell surfaces only stretch over the full monitor when both
        # opposite edges are anchored, and GTK still needs a concrete default
        # size before presenting.  An un-sized transparent window ends up as a
        # tiny surface that lets outside clicks fall through to clients below.
        win.set_default_size(max(1, width), max(1, height))

        area = Gtk.DrawingArea()
        area.set_hexpand(True)
        area.set_vexpand(True)
        area.set_content_width(max(1, width))
        area.set_content_height(max(1, height))
        area.set_draw_func(lambda *_args: None)
        click = Gtk.GestureClick()
        click.set_button(0)
        click.connect("pressed", lambda *_args: self.close())
        area.add_controller(click)
        win.set_child(area)
        # Also catch presses on the window itself in case the child does not
        # grow to the full monitor on a given compositor.
        window_click = Gtk.GestureClick()
        window_click.set_button(0)
        window_click.connect("pressed", lambda *_args: self.close())
        win.add_controller(window_click)
        return win

    def close(self) -> None:
        win = self.window
        closer = self.closer
        callback = self.on_close
        self.window = None
        self.closer = None
        self.kind = None
        self.monitor_name = None
        self.on_close = None
        for window in (win, closer):
            if window is None:
                continue
            try:
                window.hide()
                window.destroy()
            except Exception:  # noqa: BLE001 - window may already be gone
                pass
        if callback is not None:
            callback()
