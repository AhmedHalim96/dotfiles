"""Layer-shell window creation and destruction mixin."""

from __future__ import annotations

from gi.repository import Gdk, Gtk, GtkLayerShell


def create_layer_window(
    monitor,
    namespace: str,
    title: str,
    layer=GtkLayerShell.Layer.TOP,
):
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
    GtkLayerShell.set_layer(win, layer)
    GtkLayerShell.set_monitor(win, monitor)
    GtkLayerShell.set_exclusive_zone(win, 0)
    GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.NONE)
    return win


class WindowsMixin:
    def make_layer_window(self, monitor, namespace: str, title: str):
        return create_layer_window(monitor, namespace, title)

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

    def resize_dock_window(self) -> None:
        if self.dock_win is None:
            return
        GtkLayerShell.set_margin(
            self.dock_win, GtkLayerShell.Edge.LEFT, self.left_margin
        )
        if self.dock_area is not None:
            self.dock_area.set_size_request(self.win_w, self.win_h)
        self.dock_win.resize(self.win_w, self.win_h)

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
