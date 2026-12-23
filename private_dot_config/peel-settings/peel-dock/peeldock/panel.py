"""One independent dock panel (windows, hover, layout) per monitor."""

from __future__ import annotations

from gi.repository import GLib

from .animation import AnimationMixin
from .pointer import PointerMixin
from .render import RenderMixin
from .windows import WindowsMixin


class DockPanel(
    WindowsMixin,
    RenderMixin,
    AnimationMixin,
    PointerMixin,
):
    """A dock + reveal trigger bound to a single layer-shell output."""

    def __init__(self, app, monitor, key):
        self.app = app
        self.monitor = monitor
        self.monitor_key = key
        self.monitor_name = key[0] if isinstance(key, tuple) and key else str(key)

        self.icon_cache: dict[int, object] = {}
        self.dock_win = None
        self.dock_area = None
        self.trigger_win = None
        self.trigger_area = None

        self.metrics: dict = {}
        self.icon_size = 48
        self.win_w = 1
        self.win_h = 1
        self.monitor_width = 1920
        self.left_margin = 0
        self.max_offset = 1.0
        self.base_centers: dict[int, float] = {}
        self.base_intervals: dict[int, tuple[float, float]] = {}
        self.scales: dict[int, float] = {}
        self.pointer_x: float | None = None
        self.pointer_y: float | None = None
        self.pointer_inside = False
        self.trigger_hovered = False
        self.hover_index: int | None = None
        self.offset = 0.0
        self.state = "hidden"
        self.state_start = 0.0
        self.state_from = 0.0
        self.state_to = 0.0
        self.state_duration = 0.2
        self.hide_timer_id = None
        self.reveal_timer_id = None
        self.anim_id = None
        self.last_tick = 0.0
        self.last_input_rect = None
        self.destroying = False

    # Shared application state read through the owning PeelDock instance so a
    # config/theme/client refresh is picked up by every panel.
    @property
    def dock(self):
        return self.app.dock

    @property
    def colors(self):
        return self.app.colors

    @property
    def entries(self):
        return self.app.entries

    @property
    def item_matches(self):
        return self.app.item_matches

    @property
    def icon_theme(self):
        return self.app.icon_theme

    @property
    def pixbuf_cache(self):
        return self.app.pixbuf_cache

    @property
    def running(self):
        return self.app.running

    def activate_item(self, index: int) -> None:
        self.app.activate_item(index)

    def rebuild_matches(self) -> None:
        self.app.rebuild_matches()

    def build(self) -> bool:
        self.destroying = False
        geometry = self.monitor.get_geometry()
        self.compute_metrics(max(1, geometry.width))
        self.scales = {index: 1.0 for index in self.icon_indices()}
        self.icon_cache.clear()
        self.pointer_x = None
        self.pointer_y = None
        self.pointer_inside = False
        self.trigger_hovered = False
        self.hover_index = None
        self.last_input_rect = None
        self.offset = 0.0
        self.state = "hidden"

        self.create_dock_window(self.monitor)
        if self.dock["autohide"]:
            self.create_trigger(self.monitor)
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

    def destroy(self) -> None:
        self.cancel_hide_timer()
        self.cancel_reveal_timer()
        self.stop_animation()
        self.destroy_windows()
        self.icon_cache.clear()
        self.scales = {}
