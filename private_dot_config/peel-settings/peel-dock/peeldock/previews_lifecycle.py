"""Dock hover preview lifecycle, geometry and focus handling."""

from __future__ import annotations

import math
import shutil
import subprocess
import threading
import time

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import (  # noqa: E402
    Gdk,
    GdkPixbuf,
    GLib,
    Gtk,
    GtkLayerShell,
    Pango,
    PangoCairo,
)

from peelgen.dock_clients import (
    PREVIEW_CARD_MARGIN,
    PREVIEW_CONTROLS,
    PREVIEW_FOOTER_HEIGHT,
    PREVIEW_THUMB_GAP,
    PREVIEW_THUMB_PAD,
    client_window_id,
    dock_item_identity,
    merge_preview_clients,
    preview_card_size,
    preview_control_layout,
    preview_grid_layout,
)

from .config import log
from .render import rounded_rect, set_rgba
from .windows import create_layer_window


PREVIEW_REFRESH_MS = 800
THUMBNAIL_TTL = 8.0
THUMBNAIL_MAX_SIZE = (640, 400)
THUMBNAIL_CACHE_LIMIT = 64


class PreviewLifecycleMixin:
    def preview_is_open_for(self, panel, item: dict, windows: list[dict]) -> bool:
        if self.preview_win is None or self.preview_panel is not panel:
            return False
        if dock_item_identity(item) != self.preview_identity:
            return False
        return [
            client_window_id(window) for window in windows
        ] == [
            client_window_id(window) for window in self.preview_clients
        ]

    def client_is_global(self, client: dict) -> bool:
        cid = client_window_id(client)
        if isinstance(cid, int):
            source = getattr(self, "clients", {}).get(cid)
            if isinstance(source, dict):
                return bool(source.get("is_global"))
        return bool(client.get("is_global"))

    def client_is_floating(self, client: dict) -> bool:
        cid = client_window_id(client)
        if isinstance(cid, int):
            source = getattr(self, "clients", {}).get(cid)
            if isinstance(source, dict):
                return bool(source.get("is_floating"))
        return bool(client.get("is_floating"))

    def _preview_anchor_x(self, panel, index: int) -> float:
        try:
            layout = panel.compute_layout(panel.offset)
            entries = layout["entries"]
            if 0 <= index < len(entries):
                return float(panel.left_margin) + float(entries[index]["center"])
        except Exception:
            pass
        return (
            float(getattr(panel, "left_margin", 0.0))
            + float(getattr(panel, "win_w", 1)) / 2.0
        )

    def _preview_geometry(
        self,
        panel,
        count: int,
        anchor_x: float,
        monitor_w: int | None = None,
        monitor_h: int | None = None,
    ) -> tuple[int, int, dict, int, int, int, int]:
        if monitor_w is None or monitor_h is None:
            monitor_w, monitor_h = self._preview_monitor_size(panel)
        card = preview_card_size(monitor_w, monitor_h)
        layout = preview_grid_layout(
            count,
            monitor_w,
            card_w=int(card["card_w"]),
            card_h=int(card["card_h"]),
        )
        width = max(1, int(layout["width"]))
        height = max(1, int(layout["height"]))
        left = self._preview_left_for(anchor_x, width, monitor_w)

        floor = panel.compute_layout(panel.offset)
        icon = float(panel.icon_size)
        max_scale = max(1.0, float(panel.metrics.get("max_scale", 1.0)))
        icon_top = float(floor["icon_bottom"]) - icon * max_scale
        bottom = int(round(float(panel.win_h) - icon_top + 10.0))
        bottom = max(0, bottom)
        if height + PREVIEW_CARD_MARGIN + bottom > monitor_h:
            bottom = max(0, int(monitor_h - height - PREVIEW_CARD_MARGIN))
        return monitor_w, monitor_h, layout, width, height, left, bottom

    def _update_preview_window_set(
        self, panel, windows: list[dict], target_index: int
    ) -> None:
        """Update the open preview in place when its window set changes."""
        if self.preview_win is None or self.preview_panel is not panel:
            return
        ordered = merge_preview_clients(self.preview_clients, windows)
        if not ordered:
            self.close_preview()
            return
        anchor_x = self._preview_anchor_x(panel, target_index)
        monitor_w, monitor_h, layout, width, height, left, bottom = (
            self._preview_geometry(panel, len(ordered), anchor_x)
        )
        self.preview_clients = ordered
        self.preview_suppress_leave_until = time.monotonic() + 0.35
        self.preview_layout = layout
        self.preview_monitor_w = monitor_w
        self.preview_monitor_h = monitor_h
        self.preview_width = width
        self.preview_height = height
        self.preview_left = left
        self.preview_bottom = bottom
        hover = getattr(self, "preview_hover", None)
        if isinstance(hover, tuple) and len(hover) == 2:
            index = hover[1]
            if not isinstance(index, int) or index < 0 or index >= len(ordered):
                self.preview_hover = None
        area = self.preview_area
        if area is not None:
            area.set_size_request(width, height)
        win = self.preview_win
        if win is not None:
            try:
                win.set_default_size(width, height)
                win.resize(width, height)
            except Exception:
                pass
            try:
                GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, int(left))
                GtkLayerShell.set_margin(
                    win, GtkLayerShell.Edge.BOTTOM, int(bottom)
                )
            except Exception:
                pass
        current_ids = {client_window_id(client) for client in ordered}
        self.preview_pixbufs = {
            cid: pixbuf
            for cid, pixbuf in (self.preview_pixbufs or {}).items()
            if cid in current_ids
        }
        self.preview_unavailable = {
            cid
            for cid in (getattr(self, "preview_unavailable", set()) or set())
            if cid in current_ids
        }
        self._request_preview_thumbnails()
        self._queue_preview_draw()

    def open_preview(self, panel, index: int, anchor_x: float) -> None:
        if not self.running or panel is None or panel.destroying:
            return
        if self.context_menu_open:
            return
        self.cancel_preview_close()
        if not self.dock.get("show_previews", True):
            return
        items = panel.items()
        if index < 0 or index >= len(items):
            self.close_preview()
            return
        item = items[index]
        windows = panel.item_windows(index)
        if not windows:
            self.close_preview()
            return
        identity = dock_item_identity(item)

        if (
            self.preview_win is not None
            and self.preview_panel is panel
            and self.preview_identity == identity
        ):
            self.cancel_preview_close()
            if [
                client_window_id(window) for window in self.preview_clients
            ] != [client_window_id(window) for window in windows]:
                self._update_preview_window_set(panel, windows, index)
            else:
                self.preview_clients = [dict(window) for window in windows]
                self._move_preview_left(panel, anchor_x)
                self._request_preview_thumbnails()
                self._queue_preview_draw()
            self._start_preview_refresh()
            return

        self._destroy_preview_window()
        monitor_w, monitor_h, layout, width, height, left, bottom = (
            self._preview_geometry(panel, len(windows), anchor_x)
        )

        win = create_layer_window(
            panel.monitor,
            "peel-dock-preview",
            "Peel dock preview",
            layer=GtkLayerShell.Layer.OVERLAY,
        )
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, int(left))
        GtkLayerShell.set_margin(win, GtkLayerShell.Edge.BOTTOM, int(bottom))
        area = Gtk.DrawingArea()
        area.set_size_request(width, height)
        area.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON_PRESS_MASK
        )
        area.connect("draw", self.on_preview_draw)
        area.connect("enter-notify-event", self.on_preview_enter)
        area.connect("leave-notify-event", self.on_preview_leave)
        area.connect("motion-notify-event", self.on_preview_motion)
        area.connect("button-press-event", self.on_preview_button)
        win.add(area)
        win.set_default_size(width, height)
        win.resize(width, height)

        self.preview_win = win
        self.preview_area = area
        self.preview_panel = panel
        self.preview_identity = identity
        self.preview_generation = int(getattr(self, "preview_generation", 0)) + 1
        self.preview_clients = [dict(window) for window in windows]
        self.preview_pixbufs = {}
        self.preview_unavailable = set()
        self.preview_layout = layout
        self.preview_hover = None
        self.preview_pointer_inside = False
        self.preview_left = int(left)
        self.preview_bottom = int(bottom)
        self.preview_width = width
        self.preview_height = height
        self.preview_monitor_w = monitor_w
        self.preview_monitor_h = monitor_h
        self._request_preview_thumbnails()
        self._start_preview_refresh()
        win.show_all()
        self.queue_draw()

    def refresh_preview_for_panel(self, panel) -> None:
        if self.preview_win is None or self.preview_panel is not panel:
            return
        if not self.dock.get("show_previews", True):
            self.close_preview(schedule_panel_hide=False)
            return
        items = panel.items()
        target_index = None
        identity = self.preview_identity
        for index, item in enumerate(items):
            if dock_item_identity(item) == identity:
                target_index = index
                break
        if target_index is None:
            self.close_preview()
            return
        windows = panel.item_windows(target_index)
        if not windows:
            self.close_preview()
            return
        old_ids = [client_window_id(window) for window in self.preview_clients]
        new_ids = [client_window_id(window) for window in windows]
        if old_ids != new_ids and set(old_ids) == set(new_ids):
            # Focus changes reorder windows in MRU order. Keep the open
            # preview's card order stable while updating its metadata.
            by_id = {
                client_window_id(window): window for window in windows
            }
            if len(by_id) == len(windows):
                self.preview_clients = [
                    dict(by_id.get(cid, current))
                    for cid, current in zip(old_ids, self.preview_clients)
                ]
                self._request_preview_thumbnails(force=True)
                self._queue_preview_draw()
                return
        if old_ids != new_ids:
            self._update_preview_window_set(panel, windows, target_index)
            return
        self.preview_clients = [dict(window) for window in windows]
        self._request_preview_thumbnails()
        self._queue_preview_draw()

    def close_preview(self, schedule_panel_hide: bool = True) -> None:
        panel = self.preview_panel
        self.cancel_preview_close()
        self._destroy_preview_window()
        if not schedule_panel_hide or panel is None:
            return
        try:
            panel.cancel_preview_timer()
        except Exception:
            pass
        if (
            not getattr(panel, "destroying", False)
            and not panel.pointer_inside
            and not panel.trigger_hovered
        ):
            panel.schedule_hide()

    def close_preview_for_panel(self, panel, schedule_panel_hide: bool = False) -> None:
        if self.preview_win is None or self.preview_panel is not panel:
            return
        self.close_preview(schedule_panel_hide=schedule_panel_hide)

    def _destroy_preview_window(self) -> None:
        win = self.preview_win
        self.cancel_preview_refresh()
        self.cancel_preview_focus()
        self.preview_focus_client_id = None
        self.preview_generation = int(getattr(self, "preview_generation", 0)) + 1
        self.preview_win = None
        self.preview_area = None
        self.preview_panel = None
        self.preview_identity = None
        self.preview_clients = []
        self.preview_pixbufs = {}
        self.preview_unavailable = set()
        self.preview_layout = None
        self.preview_hover = None
        self.preview_pointer_inside = False
        self.preview_left = 0
        self.preview_bottom = 0
        self.preview_width = 0
        self.preview_height = 0
        if win is not None:
            try:
                win.hide()
                win.destroy()
            except Exception:
                pass

    def cancel_preview_close(self) -> None:
        timer = getattr(self, "preview_close_timer_id", None)
        if timer is not None:
            try:
                GLib.source_remove(timer)
            except Exception:
                pass
            self.preview_close_timer_id = None

    def cancel_preview_refresh(self) -> None:
        timer = getattr(self, "preview_refresh_timer_id", None)
        if timer is not None:
            try:
                GLib.source_remove(timer)
            except Exception:
                pass
            self.preview_refresh_timer_id = None

    def cancel_preview_focus(self) -> None:
        timer = getattr(self, "preview_focus_timer_id", None)
        if timer is not None:
            try:
                GLib.source_remove(timer)
            except Exception:
                pass
            self.preview_focus_timer_id = None

    def _focus_preview_hover(self, hit) -> None:
        if hit is None:
            self.cancel_preview_focus()
            self.preview_focus_client_id = None
            return
        index = hit[1]
        if index < 0 or index >= len(self.preview_clients):
            return
        preview_client = self.preview_clients[index]
        if preview_client.get("minimized") or preview_client.get("is_minimized"):
            self.cancel_preview_focus()
            self.preview_focus_client_id = None
            return
        client_id = client_window_id(preview_client)
        if not isinstance(client_id, int):
            return
        if client_id == getattr(self, "preview_focus_client_id", None):
            return
        self.cancel_preview_focus()
        self.preview_focus_client_id = client_id
        client = self.clients.get(client_id)
        if isinstance(client, dict) and (
            client.get("is_focused")
            or client.get("is_minimized")
            or client_id == self.focused_client_id
        ):
            return
        if client_id == getattr(self, "focused_client_id", None):
            return
        self.preview_focus_timer_id = GLib.timeout_add(
            120, self._preview_focus_timeout, client_id
        )

    def _preview_focus_timeout(self, client_id: int) -> bool:
        self.preview_focus_timer_id = None
        if self.preview_win is None:
            return False
        if getattr(self, "preview_focus_client_id", None) != client_id:
            return False
        if not self.running:
            return False
        if client_id == getattr(self, "focused_client_id", None):
            return False
        client = self.clients.get(client_id)
        if isinstance(client, dict) and (
            client.get("is_focused")
            or client.get("is_minimized")
            or client.get("minimized")
        ):
            return False
        self.focus_client_by_id(client_id)
        return False

    def _start_preview_refresh(self) -> None:
        self.cancel_preview_refresh()
        if self.preview_win is None:
            return
        self.preview_refresh_timer_id = GLib.timeout_add(
            PREVIEW_REFRESH_MS, self._preview_refresh_timeout
        )

    def _preview_refresh_timeout(self) -> bool:
        self.preview_refresh_timer_id = None
        if self.preview_win is None or not self.running:
            return False
        if not self.dock.get("show_previews", True):
            self.close_preview()
            return False
        self._request_preview_thumbnails(force=True)
        if self.preview_win is not None:
            self.preview_refresh_timer_id = GLib.timeout_add(
                PREVIEW_REFRESH_MS, self._preview_refresh_timeout
            )
        return False

    def schedule_close_preview(self, delay_ms: int = 180) -> None:
        if self.preview_win is None:
            return
        self.cancel_preview_close()
        self.preview_close_timer_id = GLib.timeout_add(
            max(0, int(delay_ms)), self._preview_close_timeout
        )

    def _preview_close_timeout(self) -> bool:
        self.preview_close_timer_id = None
        if self.context_menu_open:
            return False
        if self.preview_win is not None:
            self.close_preview()
        return False

    # ------------------------------------------------------------------
    # Placement / sizes
    # ------------------------------------------------------------------

    def _preview_monitor_size(self, panel) -> tuple[int, int]:
        width = 0
        height = 0
        try:
            geometry = panel.monitor.get_geometry()
            width = int(geometry.width or 0)
            height = int(geometry.height or 0)
        except Exception:
            width = 0
            height = 0
        if width <= 0 or height <= 0:
            source = getattr(self, "monitors", {}).get(panel.monitor_name) or {}
            try:
                width = int(source.get("width") or width or 1920)
                height = int(source.get("height") or height or 1080)
            except (TypeError, ValueError):
                width, height = 1920, 1080
        return max(1, width), max(1, height)

    @staticmethod
    def _preview_left_for(anchor_x: float, width: int, monitor_w: int) -> int:
        if width + 2 * PREVIEW_CARD_MARGIN <= monitor_w:
            low = PREVIEW_CARD_MARGIN
            high = monitor_w - PREVIEW_CARD_MARGIN - width
        else:
            low = 0
            high = max(0, monitor_w - width)
        target = int(round(float(anchor_x) - width / 2.0))
        return max(low, min(high, target))

    def _move_preview_left(self, panel, anchor_x: float) -> None:
        if self.preview_win is None:
            return
        left = self._preview_left_for(
            anchor_x, self.preview_width, self.preview_monitor_w
        )
        if left == self.preview_left:
            return
        self.preview_left = left
        try:
            GtkLayerShell.set_margin(
                self.preview_win, GtkLayerShell.Edge.LEFT, int(left)
            )
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Thumbnail capture / cache
    # ------------------------------------------------------------------
