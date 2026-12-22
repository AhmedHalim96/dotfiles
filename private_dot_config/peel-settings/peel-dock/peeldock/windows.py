"""Layer-shell window creation and initial layout mixin."""

from __future__ import annotations

from gi.repository import Gdk, GLib, Gtk, GtkLayerShell

from .config import log


class WindowsMixin:
    def make_layer_window(self, monitor, namespace: str, title: str):
        win = Gtk.Window(title=title)
        win.set_decorated(False)
        win.set_app_paintable(True)
        screen = win.get_screen()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                win.set_visual(visual)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_accept_focus(False)
        win.set_focus_on_map(False)
        win.set_resizable(False)
        win.connect("delete-event", lambda *_: True)
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, namespace)
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.TOP)
        GtkLayerShell.set_monitor(win, monitor)
        GtkLayerShell.set_exclusive_zone(win, 0)
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.NONE)
        return win

    def create_trigger(self, monitor) -> None:
        reveal_zone = self.dock["reveal_zone"]
        win = self.make_layer_window(monitor, "peel-dock-trigger", "Peel dock trigger")
        for edge in (
            GtkLayerShell.Edge.LEFT,
            GtkLayerShell.Edge.RIGHT,
            GtkLayerShell.Edge.BOTTOM,
        ):
            GtkLayerShell.set_anchor(win, edge, True)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, 0)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.RIGHT, 0)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.BOTTOM, 0)
        area = Gtk.DrawingArea()
        area.set_size_request(1, reveal_zone)
        area.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON_PRESS_MASK
        )
        area.connect("draw", self.on_trigger_draw)
        area.connect("enter-notify-event", self.on_trigger_enter)
        area.connect("motion-notify-event", self.on_trigger_motion)
        area.connect("leave-notify-event", self.on_trigger_leave)
        area.connect("button-press-event", self.on_trigger_button)
        win.add(area)
        win.set_default_size(1, reveal_zone)
        self.trigger_win = win
        self.trigger_area = area
        win.show_all()

    def create_dock_window(self, monitor) -> None:
        win = self.make_layer_window(monitor, "peel-dock", "Peel dock")
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, self.left_margin)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.BOTTOM, 0)
        area = Gtk.DrawingArea()
        area.set_size_request(self.win_w, self.win_h)
        area.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON_PRESS_MASK
        )
        area.connect("draw", self.on_dock_draw)
        area.connect("size-allocate", self.on_dock_allocate)
        area.connect("enter-notify-event", self.on_dock_enter)
        area.connect("motion-notify-event", self.on_dock_motion)
        area.connect("leave-notify-event", self.on_dock_leave)
        area.connect("button-press-event", self.on_dock_button)
        win.add(area)
        win.set_default_size(self.win_w, self.win_h)
        win.resize(self.win_w, self.win_h)
        self.dock_win = win
        self.dock_area = area

    def destroy_windows(self) -> None:
        self.destroying = True
        for attr in ("dock_win", "trigger_win"):
            win = getattr(self, attr, None)
            if win is not None:
                try:
                    win.hide()
                    win.destroy()
                except Exception:
                    pass
            setattr(self, attr, None)
        self.dock_area = None
        self.trigger_area = None
        self.destroying = False

    def build_windows(self) -> bool:
        self.cancel_hide_timer()
        self.cancel_reveal_timer()
        self.stop_animation()
        self.destroy_windows()
        monitor, key = self.resolve_monitor()
        if monitor is None:
            log("no monitor is available yet")
            return False
        self.monitor = monitor
        self.monitor_key = key
        geometry = monitor.get_geometry()
        self.compute_metrics(max(1, geometry.width))
        self.scales = {index: 1.0 for index in self.icon_indices()}
        self.icon_cache.clear()
        self.pointer_x = None
        self.pointer_y = None
        self.pointer_inside = False
        self.trigger_hovered = False
        self.hover_index = None
        self.last_input_rect = None
        self.rebuild_matches()

        self.create_dock_window(monitor)
        if self.dock["autohide"]:
            self.create_trigger(monitor)
            self.offset = float(self.max_offset)
            self.state = "hidden"
        else:
            self.offset = 0.0
            self.state = "visible"
            if self.dock_win is not None:
                self.dock_win.show_all()
            GLib.idle_add(self.finish_initial_show)
        return True

    def finish_initial_show(self) -> bool:
        if self.running and not self.dock["autohide"] and self.dock_win is not None:
            self.update_input_region()
            self.queue_draw()
        return False
