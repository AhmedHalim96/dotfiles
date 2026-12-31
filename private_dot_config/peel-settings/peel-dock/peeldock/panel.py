"""One independent dock panel (windows, hover, layout) per monitor."""

from __future__ import annotations

import time

from gi.repository import GLib

from peelgen.dock_clients import dock_item_identity, has_dock_content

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
        self.items_cache: list[dict] = []
        self.items_signature: tuple = ()
        self.structure_signature: tuple = ()
        self.empty = True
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
        self.preview_timer_id = None
        self.hover_focus_timer_id = None
        self.hover_focus_client_id: int | None = None
        self.anim_id = None
        self.last_tick = 0.0
        self.last_input_rect = None
        self.destroying = False
        self.item_shifts: dict[tuple, float] = {}
        self.shift_from: dict[tuple, float] = {}
        self.panel_width_extra = 0.0
        self.panel_extra_from = 0.0
        self.transition_start = 0.0
        self.transition_duration = 0.30
        self.settled_win_w = 1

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

    def items(self) -> list[dict]:
        return self.items_cache

    @staticmethod
    def _window_ids(item: dict) -> tuple:
        windows = item.get("windows")
        if not isinstance(windows, list):
            return ()
        result = []
        for window in windows:
            if isinstance(window, dict):
                result.append(window.get("client_id"))
        return tuple(result)

    @staticmethod
    def _structure_signature(items: list[dict]) -> tuple:
        return tuple(
            (
                item.get("type"),
                item.get("source_index"),
                item.get("pin_source_index"),
                item.get("id"),
                item.get("client_id"),
                item.get("icon"),
                DockPanel._window_ids(item),
            )
            for item in items
        )

    @staticmethod
    def _items_signature(items: list[dict]) -> tuple:
        return tuple(
            (
                item.get("type"),
                item.get("source_index"),
                item.get("pin_source_index"),
                item.get("id"),
                item.get("client_id"),
                item.get("icon"),
                item.get("title"),
                bool(item.get("focused")),
                bool(item.get("minimized")),
                DockPanel._window_ids(item),
                tuple(
                    (
                        window.get("client_id"),
                        window.get("title"),
                        bool(window.get("focused")),
                        bool(window.get("minimized")),
                    )
                    for window in (item.get("windows") or [])
                    if isinstance(window, dict)
                ),
            )
            for item in items
        )

    def refresh_items(self, force: bool = False) -> bool:
        items = self.app.display_items_for_monitor(self.monitor_name)
        signature = self._items_signature(items)
        structure = self._structure_signature(items)
        if not force and signature == self.items_signature:
            return False
        structure_changed = force or structure != self.structure_signature
        was_empty = self.empty
        old_win_w, old_win_h, old_left_margin = (
            self.win_w,
            self.win_h,
            self.left_margin,
        )
        old_centers: dict[tuple, float] = {}
        old_panel_w = 0.0
        can_animate = (
            structure_changed
            and bool(self.metrics)
            and self.state not in ("hidden", "hiding")
            and not self.empty
        )
        if can_animate:
            old_layout = self.compute_layout(self.offset)
            old_panel_w = float(old_layout["panel_w"])
            for entry in old_layout["entries"]:
                index = entry["index"]
                if index < len(self.items_cache):
                    key = dock_item_identity(self.items_cache[index])
                    old_centers[key] = float(old_left_margin) + float(entry["center"])

        self.items_cache = items
        self.items_signature = signature
        self.structure_signature = structure
        self.empty = not has_dock_content(items)
        if not self.metrics:
            self._sync_empty_state(was_empty, initial=True)
            return True
        if structure_changed:
            self.icon_cache.clear()
            self.shift_from.clear()
            self.item_shifts.clear()
            self.panel_width_extra = 0.0
            self.panel_extra_from = 0.0
            self.compute_metrics(max(1, self.monitor_width))
            target_win_w = self.win_w
            self.scales = {index: 1.0 for index in self.icon_indices()}
            if can_animate and not self.empty and old_centers:
                target_layout = self.compute_layout(self.offset)
                target_left = self.left_margin
                shifts: dict[tuple, float] = {}
                for entry in target_layout["entries"]:
                    index = entry["index"]
                    if index >= len(items):
                        continue
                    key = dock_item_identity(items[index])
                    if key not in old_centers:
                        continue
                    start = old_centers[key] - (
                        float(target_left) + float(entry["center"])
                    )
                    if abs(start) > 0.1:
                        shifts[key] = start
                extra = old_panel_w - float(target_layout["panel_w"])
                if shifts or abs(extra) > 0.1:
                    union_w = max(old_win_w, target_win_w)
                    self.set_window_width(union_w)
                    self.panel_extra_from = extra
                    self.panel_width_extra = extra
                    self.item_shifts = dict(shifts)
                    self.shift_from = dict(shifts)
                    self.transition_start = time.monotonic()
                    self.ensure_animation()
            if (
                (self.win_w, self.win_h, self.left_margin)
                != (old_win_w, old_win_h, old_left_margin)
                and not self.empty
            ):
                self.resize_dock_window()
            self.last_input_rect = None
            self.update_hover()
        self._sync_empty_state(was_empty)
        self.app.refresh_preview_for_panel(self)
        return True

    def _sync_empty_state(self, was_empty: bool, initial: bool = False) -> None:
        if self.empty:
            self.cancel_hide_timer()
            self.cancel_reveal_timer()
            self.cancel_preview_timer()
            self.cancel_hover_focus()
            self.app.close_preview_for_panel(self)
            self.stop_animation()
            self.item_shifts.clear()
            self.shift_from.clear()
            self.panel_width_extra = 0.0
            self.panel_extra_from = 0.0
            self.pointer_inside = False
            self.pointer_x = None
            self.pointer_y = None
            self.trigger_hovered = False
            self.hover_index = None
            self.offset = float(self.max_offset)
            self.state = "hidden"
            if self.dock_win is not None:
                try:
                    self.dock_win.hide()
                except Exception:
                    pass
            if self.trigger_win is not None:
                try:
                    self.trigger_win.hide()
                except Exception:
                    pass
            return
        if initial:
            return
        if was_empty:
            if self.dock["autohide"]:
                self.state = "hidden"
                self.offset = float(self.max_offset)
                if self.trigger_win is not None:
                    self.trigger_win.show_all()
            else:
                self.state = "visible"
                self.offset = 0.0
                if self.dock_win is not None:
                    self.dock_win.show_all()
                self.update_input_region()
                GLib.idle_add(self.finish_initial_show)
            return
        if self.dock["autohide"]:
            if self.trigger_win is not None and not self.trigger_win.get_visible():
                self.trigger_win.show_all()

    def activate_item(self, index: int) -> None:
        items = self.items()
        if 0 <= index < len(items):
            item = items[index]
            source = item.get("source_index")
            matches = (
                self.app.item_matches.get(source, [])
                if isinstance(source, int)
                else []
            )
            self.app.activate_spec(item, matches)

    def item_windows(self, index: int) -> list[dict]:
        items = self.items()
        if index < 0 or index >= len(items):
            return []
        return self.app.windows_for_item(items[index])

    def cancel_preview_timer(self) -> None:
        if self.preview_timer_id is not None:
            try:
                GLib.source_remove(self.preview_timer_id)
            except Exception:
                pass
            self.preview_timer_id = None

    def cancel_hover_focus(self) -> None:
        if self.hover_focus_timer_id is not None:
            try:
                GLib.source_remove(self.hover_focus_timer_id)
            except Exception:
                pass
            self.hover_focus_timer_id = None
        self.hover_focus_client_id = None

    def _client_is_focused(self, client_id: int) -> bool:
        client = (getattr(self.app, "clients", {}) or {}).get(client_id)
        if isinstance(client, dict) and (
            client.get("is_focused") or client.get("focused")
        ):
            return True
        return getattr(self.app, "focused_client_id", None) == client_id

    def _hover_focus_target(self) -> int | None:
        index = self.hover_index
        if index is None:
            return None
        items = self.items()
        if index < 0 or index >= len(items):
            return None
        if items[index].get("type") == "separator":
            return None
        if items[index].get("minimized"):
            return None
        windows = self.item_windows(index)
        if not windows:
            return None
        representative = next(
            (window for window in windows if window.get("focused")),
            None,
        )
        if representative is None:
            representative = next(
                (window for window in windows if not window.get("minimized")),
                windows[0],
            )
        if representative.get("minimized"):
            return None
        client_id = representative.get("client_id")
        if not isinstance(client_id, int) or isinstance(client_id, bool):
            return None
        return client_id

    def schedule_hover_focus(self) -> None:
        if (
            not self.running
            or self.destroying
            or not self.pointer_inside
            or self.app.context_menu_open
        ):
            self.cancel_hover_focus()
            return
        client_id = self._hover_focus_target()
        if client_id is None or self._client_is_focused(client_id):
            self.cancel_hover_focus()
            return
        if self.hover_focus_client_id == client_id:
            return
        self.cancel_hover_focus()
        self.hover_focus_client_id = client_id
        self.hover_focus_timer_id = GLib.timeout_add(
            120, self.hover_focus_timeout, client_id
        )

    def hover_focus_timeout(self, client_id: int) -> bool:
        self.hover_focus_timer_id = None
        if (
            not self.running
            or self.destroying
            or not self.pointer_inside
            or self.app.context_menu_open
        ):
            self.hover_focus_client_id = None
            return False
        if self.hover_focus_client_id != client_id:
            return False
        if self._hover_focus_target() != client_id:
            self.hover_focus_client_id = None
            return False
        if self._client_is_focused(client_id):
            self.hover_focus_client_id = None
            return False
        self.app.focus_client_by_id(client_id)
        return False

    def schedule_hover_preview(self) -> None:
        self.cancel_preview_timer()
        if self.app.context_menu_open:
            return
        if not self.dock.get("show_previews", True):
            self.app.close_preview_for_panel(self)
            return
        index = self.hover_index
        if index is None:
            return
        items = self.items()
        if index < 0 or index >= len(items):
            return
        item = items[index]
        windows = self.item_windows(index)
        if not windows:
            self.app.close_preview_for_panel(self)
            return
        self.app.cancel_preview_close()
        if self.app.preview_is_open_for(self, item, windows):
            return
        self.preview_timer_id = GLib.timeout_add(260, self.preview_timeout)

    def preview_timeout(self) -> bool:
        self.preview_timer_id = None
        if (
            not self.running
            or self.destroying
            or self.app.context_menu_open
            or not self.pointer_inside
            or self.hover_index is None
        ):
            return False
        if self.state not in ("visible", "showing"):
            return False
        index = self.hover_index
        items = self.items()
        if index < 0 or index >= len(items):
            return False
        windows = self.item_windows(index)
        if not windows:
            return False
        layout = self.compute_layout(self.offset)
        entries = layout["entries"]
        if index >= len(entries):
            return False
        anchor_x = float(self.left_margin) + float(entries[index]["center"])
        self.app.open_preview(self, index, anchor_x)
        return False

    def rebuild_matches(self) -> None:
        self.app.rebuild_matches()

    def build(self) -> bool:
        self.destroying = False
        geometry = self.monitor.get_geometry()
        self.items_cache = self.app.display_items_for_monitor(self.monitor_name)
        self.empty = not has_dock_content(self.items_cache)
        self.items_signature = self._items_signature(self.items_cache)
        self.structure_signature = self._structure_signature(self.items_cache)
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
            self._sync_empty_state(True, initial=True)
        elif self.empty:
            self.offset = float(self.max_offset)
            self.state = "hidden"
            self._sync_empty_state(True, initial=True)
        else:
            self.offset = 0.0
            self.state = "visible"
            if self.dock_win is not None:
                self.dock_win.show_all()
            GLib.idle_add(self.finish_initial_show)
        return True

    def finish_initial_show(self) -> bool:
        if (
            self.running
            and not self.empty
            and not self.dock["autohide"]
            and self.dock_win is not None
        ):
            self.update_input_region()
            self.queue_draw()
        return False

    def destroy(self) -> None:
        self.cancel_hide_timer()
        self.cancel_reveal_timer()
        self.cancel_preview_timer()
        self.cancel_hover_focus()
        self.app.close_preview_for_panel(self)
        self.stop_animation()
        self.destroy_windows()
        self.icon_cache.clear()
        self.scales = {}
        self.item_shifts.clear()
        self.shift_from.clear()
