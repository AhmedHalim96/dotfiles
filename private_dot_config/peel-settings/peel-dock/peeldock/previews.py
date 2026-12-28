"""macOS-style hover previews with live window thumbnails."""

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


class PreviewMixin:
    """Hover preview popover, window thumbnail cache and card interactions."""

    # ------------------------------------------------------------------
    # Lifecycle / state
    # ------------------------------------------------------------------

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
        client_id = client_window_id(self.preview_clients[index])
        if not isinstance(client_id, int):
            return
        if client_id == getattr(self, "preview_focus_client_id", None):
            return
        self.cancel_preview_focus()
        self.preview_focus_client_id = client_id
        client = self.clients.get(client_id)
        if isinstance(client, dict) and (
            client.get("is_focused")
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
        if isinstance(client, dict) and client.get("is_focused"):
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

    def _request_preview_thumbnails(self, force: bool = False) -> None:
        for client in list(self.preview_clients):
            self._ensure_preview_thumbnail(client, force=force)

    def _ensure_preview_thumbnail(self, client: dict, force: bool = False) -> None:
        cid = client_window_id(client)
        if not isinstance(cid, int):
            return
        foreign = str(client.get("foreign_toplevel_id") or "")
        cached = self.thumbnail_cache.get(cid)
        now = time.monotonic()
        unavailable = getattr(self, "preview_unavailable", set())
        if not force and cached and cached[0] == foreign and now - cached[1] < THUMBNAIL_TTL:
            self.preview_pixbufs[cid] = cached[2]
            if cached[2] is None:
                unavailable.add(cid)
            else:
                unavailable.discard(cid)
            return
        if client.get("minimized"):
            self.preview_pixbufs[cid] = None
            unavailable.discard(cid)
            return
        if not foreign or not shutil.which("grim"):
            self.preview_pixbufs[cid] = None
            unavailable.add(cid)
            return
        if cached and cached[0] == foreign:
            self.preview_pixbufs[cid] = cached[2]
            if cached[2] is None:
                unavailable.add(cid)
            else:
                unavailable.discard(cid)
        if cid in self.thumbnail_loading:
            return
        self._request_thumbnail(cid, foreign)

    def _request_thumbnail(self, client_id: int, foreign: str) -> None:
        if client_id in self.thumbnail_loading:
            return
        grim = shutil.which("grim")
        if not grim:
            return
        self.thumbnail_loading.add(client_id)

        def worker() -> None:
            data = None
            try:
                result = subprocess.run(
                    [
                        grim,
                        "-T",
                        foreign,
                        "-s",
                        "0.5",
                        "-t",
                        "jpeg",
                        "-q",
                        "80",
                        "-",
                    ],
                    capture_output=True,
                    timeout=8,
                )
                if result.returncode == 0 and result.stdout:
                    data = result.stdout
            except (OSError, subprocess.TimeoutExpired) as exc:
                log(f"window preview capture failed: {exc}")
            GLib.idle_add(self._finish_thumbnail, client_id, foreign, data)

        threading.Thread(target=worker, daemon=True).start()

    def _decode_thumbnail(self, data: bytes):
        try:
            loader = GdkPixbuf.PixbufLoader.new_with_type("jpeg")
            loader.write(data)
            loader.close()
            pixbuf = loader.get_pixbuf()
        except Exception:
            return None
        if pixbuf is None:
            return None
        width = pixbuf.get_width()
        height = pixbuf.get_height()
        if width <= 0 or height <= 0:
            return None
        max_w, max_h = THUMBNAIL_MAX_SIZE
        factor = min(1.0, max_w / float(width), max_h / float(height))
        if factor < 0.999:
            pixbuf = pixbuf.scale_simple(
                max(1, int(round(width * factor))),
                max(1, int(round(height * factor))),
                GdkPixbuf.InterpType.BILINEAR,
            )
        return pixbuf

    def _finish_thumbnail(
        self, client_id: int, foreign: str, data: bytes | None
    ) -> bool:
        self.thumbnail_loading.discard(client_id)
        pixbuf = self._decode_thumbnail(data) if data else None
        unavailable = getattr(self, "preview_unavailable", set())
        if pixbuf is None:
            unavailable.add(client_id)
        else:
            unavailable.discard(client_id)
        now = time.monotonic()
        self.thumbnail_cache[client_id] = (foreign, now, pixbuf)
        if len(self.thumbnail_cache) > THUMBNAIL_CACHE_LIMIT:
            ordered = sorted(
                self.thumbnail_cache.items(), key=lambda item: item[1][1]
            )
            for old_id, _entry in ordered[
                : len(self.thumbnail_cache) - THUMBNAIL_CACHE_LIMIT
            ]:
                self.thumbnail_cache.pop(old_id, None)
        if self.preview_win is not None and any(
            client_window_id(client) == client_id
            for client in self.preview_clients
        ):
            self.preview_pixbufs[client_id] = pixbuf
            self._queue_preview_draw()
        return False

    # ------------------------------------------------------------------
    # Cairo rendering
    # ------------------------------------------------------------------

    def _preview_color(self, name: str, fallback=(1.0, 1.0, 1.0, 1.0)):
        value = self.colors.get(name)
        return value if isinstance(value, tuple) and len(value) == 4 else fallback

    def _preview_cards(self) -> list[dict]:
        layout = self.preview_layout
        if not isinstance(layout, dict) or not layout.get("cols"):
            return []
        pad = int(layout["pad"])
        gap = int(layout["gap"])
        card_w = int(layout["card_w"])
        card_h = int(layout["card_h"])
        cols = int(layout["cols"])
        thumb_w = max(1, card_w - 2 * PREVIEW_THUMB_PAD)
        thumb_h = max(
            1,
            card_h
            - 2 * PREVIEW_THUMB_PAD
            - PREVIEW_THUMB_GAP
            - PREVIEW_FOOTER_HEIGHT,
        )
        cards: list[dict] = []
        for index, client in enumerate(self.preview_clients):
            row, col = divmod(index, cols)
            x = pad + col * (card_w + gap)
            y = pad + row * (card_h + gap)
            thumb = (
                x + PREVIEW_THUMB_PAD,
                y + PREVIEW_THUMB_PAD,
                thumb_w,
                thumb_h,
            )
            footer_y = y + PREVIEW_THUMB_PAD + thumb_h + PREVIEW_THUMB_GAP
            controls = preview_control_layout(card_w, card_h)
            for control in controls.values():
                center_x, center_y = control["center"]
                control["center"] = (x + center_x, y + center_y)
                rect_x, rect_y, rect_w, rect_h = control["rect"]
                control["rect"] = (x + rect_x, y + rect_y, rect_w, rect_h)
            cards.append(
                {
                    "index": index,
                    "client": client,
                    "rect": (x, y, card_w, card_h),
                    "thumb": thumb,
                    "controls": controls,
                    "close": controls["close"]["rect"],
                    "close_center": controls["close"]["center"],
                    "global": self.client_is_global(client),
                    "floating": self.client_is_floating(client),
                    "footer_y": footer_y,
                }
            )
        return cards

    def _preview_hit(self, x: float, y: float):
        for card in reversed(self._preview_cards()):
            for kind in PREVIEW_CONTROLS:
                cx, cy, cw, ch = card["controls"][kind]["rect"]
                if cx <= x <= cx + cw and cy <= y <= cy + ch:
                    return (kind, card["index"])
            rx, ry, rw, rh = card["rect"]
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                return ("card", card["index"])
        return None

    def _draw_pango_text(
        self,
        cr,
        text: str,
        x: float,
        y: float,
        max_width: float,
        height: float,
        rgba,
        size: float = 10.5,
        weight: str = "normal",
        align: str = "left",
    ) -> None:
        if not text:
            return
        layout = PangoCairo.create_layout(cr)
        desc = Pango.FontDescription()
        desc.set_family("Sans")
        desc.set_absolute_size(size * Pango.SCALE)
        if weight == "bold":
            desc.set_weight(Pango.Weight.BOLD)
        layout.set_font_description(desc)
        layout.set_text(text, -1)
        layout.set_width(max(1, int(max_width * Pango.SCALE)))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_single_paragraph_mode(True)
        _pw, ph = layout.get_pixel_size()
        draw_x = x
        if align == "center":
            _pw2, _ph2 = layout.get_pixel_size()
            draw_x = x + (max_width - _pw2) / 2.0
        draw_y = y + max(0.0, (height - ph) / 2.0)
        set_rgba(cr, rgba)
        cr.move_to(draw_x, draw_y)
        PangoCairo.show_layout(cr, layout)

    def _draw_pixbuf_fit(self, cr, pixbuf, rect) -> None:
        if pixbuf is None:
            return
        x, y, width, height = rect
        pw = pixbuf.get_width()
        ph = pixbuf.get_height()
        if pw <= 0 or ph <= 0 or width <= 0 or height <= 0:
            return
        scale = min(width / float(pw), height / float(ph))
        draw_w = pw * scale
        draw_h = ph * scale
        dx = x + (width - draw_w) / 2.0
        dy = y + (height - draw_h) / 2.0
        cr.save()
        cr.translate(dx, dy)
        cr.scale(draw_w / pw, draw_h / ph)
        Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0.0, 0.0)
        try:
            cr.get_source().set_filter(cairo.FILTER_GOOD)
        except Exception:
            pass
        cr.rectangle(0.0, 0.0, pw, ph)
        cr.fill()
        cr.restore()

    def _draw_pixbuf_cover(self, cr, pixbuf, rect) -> None:
        """Fill a fixed preview box, centre-cropping to match the screen ratio."""
        if pixbuf is None:
            return
        x, y, width, height = rect
        pw = pixbuf.get_width()
        ph = pixbuf.get_height()
        if pw <= 0 or ph <= 0 or width <= 0 or height <= 0:
            return
        scale = max(width / float(pw), height / float(ph))
        draw_w = pw * scale
        draw_h = ph * scale
        dx = x + (width - draw_w) / 2.0
        dy = y + (height - draw_h) / 2.0
        cr.save()
        cr.rectangle(x, y, width, height)
        cr.clip()
        cr.translate(dx, dy)
        cr.scale(draw_w / pw, draw_h / ph)
        Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0.0, 0.0)
        try:
            cr.get_source().set_filter(cairo.FILTER_GOOD)
        except Exception:
            pass
        cr.rectangle(0.0, 0.0, pw, ph)
        cr.fill()
        cr.restore()

    def _draw_preview_control(
        self,
        cr,
        kind: str,
        cx: float,
        cy: float,
        radius: float,
        hovered: bool,
        active: bool,
        fg,
        surface,
        primary,
        error,
    ) -> None:
        cr.save()
        cr.arc(cx, cy, radius, 0.0, 2.0 * math.pi)
        if hovered:
            if kind == "close":
                background = (error[0], error[1], error[2], 0.94)
                icon = fg
            else:
                background = (primary[0], primary[1], primary[2], 0.90)
                icon = surface
        elif active:
            background = (primary[0], primary[1], primary[2], 0.86)
            icon = surface
        else:
            background = (0.0, 0.0, 0.0, 0.62)
            icon = (fg[0], fg[1], fg[2], 0.92)
        cr.set_source_rgba(*background)
        cr.fill()
        set_rgba(cr, icon)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        if kind == "close":
            cr.set_line_width(1.7)
            arm = 4.0
            cr.move_to(cx - arm, cy - arm)
            cr.line_to(cx + arm, cy + arm)
            cr.move_to(cx + arm, cy - arm)
            cr.line_to(cx - arm, cy + arm)
            cr.stroke()
        elif kind == "maximize":
            cr.set_line_width(1.6)
            cr.rectangle(cx - 4.0, cy - 4.0, 8.0, 8.0)
            cr.stroke()
        elif kind == "minimize":
            cr.set_line_width(1.8)
            cr.move_to(cx - 4.5, cy + 2.5)
            cr.line_to(cx + 4.5, cy + 2.5)
            cr.stroke()
        elif kind == "global":
            # Globe: outer circle, meridian ellipse and equator.
            globe_r = 4.8
            cr.set_line_width(1.35)
            cr.arc(cx, cy, globe_r, 0.0, 2.0 * math.pi)
            cr.stroke()
            cr.save()
            cr.translate(cx, cy)
            cr.scale(globe_r * 0.46, globe_r)
            cr.arc(0.0, 0.0, 1.0, 0.0, 2.0 * math.pi)
            cr.restore()
            cr.stroke()
            cr.move_to(cx - globe_r, cy)
            cr.line_to(cx + globe_r, cy)
            cr.stroke()
        elif kind == "floating":
            # Two overlapping windows: back outline plus a cut-out front card.
            cr.set_line_width(1.3)
            rounded_rect(cr, cx - 6.2, cy - 5.2, 8.2, 7.2, 1.8)
            cr.stroke()
            rounded_rect(cr, cx - 2.0, cy - 1.5, 8.2, 7.2, 1.8)
            cr.set_source_rgba(*background)
            cr.fill_preserve()
            set_rgba(cr, icon)
            cr.stroke()
        cr.restore()

    def draw_preview(self, cr) -> None:
        if self.preview_win is None or not isinstance(self.preview_layout, dict):
            return
        width = self.preview_width
        height = self.preview_height
        radius = 16.0
        rounded_rect(cr, 0.5, 0.5, max(1.0, width - 1.0), max(1.0, height - 1.0), radius)
        set_rgba(cr, self._preview_color("dock_background"))
        cr.fill_preserve()
        set_rgba(cr, self._preview_color("dock_border"))
        cr.set_line_width(1.2)
        cr.stroke()

        fg = self._preview_color("dock_fg")
        primary = self._preview_color("dock_primary")
        surface = self._preview_color("dock_surface")
        error = self._preview_color("dock_error")
        dim = self._preview_color("dock_dim")

        for card in self._preview_cards():
            index = card["index"]
            client = card["client"]
            x, y, card_w, card_h = card["rect"]
            hover = self.preview_hover
            hovered = hover == ("card", index) or (
                isinstance(hover, tuple)
                and len(hover) == 2
                and hover[1] == index
                and hover[0] in PREVIEW_CONTROLS
            )
            focused = bool(client.get("focused"))
            rounded_rect(cr, x, y, card_w, card_h, 12.0)
            set_rgba(cr, surface, 0.98)
            cr.fill_preserve()
            if hovered:
                set_rgba(cr, primary, 0.85)
                cr.set_line_width(1.4)
            elif focused:
                set_rgba(cr, primary, 0.45)
                cr.set_line_width(1.2)
            else:
                set_rgba(cr, fg, 0.12)
                cr.set_line_width(1.0)
            cr.stroke()

            tx, ty, tw, th = card["thumb"]
            rounded_rect(cr, tx, ty, tw, th, 9.0)
            cr.save()
            cr.clip()
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.38)
            cr.paint()
            cid = client_window_id(client)
            pixbuf = self.preview_pixbufs.get(cid)
            if pixbuf is not None:
                self._draw_pixbuf_cover(cr, pixbuf, (tx, ty, tw, th))
            else:
                icon_name = str(
                    client.get("icon") or "application-x-executable"
                )
                icon = self._load_menu_icon(icon_name, 64)
                if icon is not None:
                    self._draw_pixbuf_fit(
                        cr,
                        icon,
                        (
                            tx + (tw - 64) / 2.0,
                            ty + (th - 64) / 2.0 - 7,
                            64,
                            64,
                        ),
                    )
                if client.get("minimized"):
                    label = "Minimized"
                elif cid in getattr(self, "preview_unavailable", set()):
                    label = "Preview unavailable"
                else:
                    label = "Loading preview…"
                self._draw_pango_text(
                    cr,
                    label,
                    tx,
                    ty + th - 24,
                    tw,
                    18,
                    dim,
                    size=9.5,
                    align="center",
                )
            cr.restore()
            rounded_rect(cr, tx, ty, tw, th, 9.0)
            set_rgba(cr, fg, 0.10)
            cr.set_line_width(1.0)
            cr.stroke()

            for kind in PREVIEW_CONTROLS:
                control = card["controls"][kind]
                ccx, ccy = control["center"]
                self._draw_preview_control(
                    cr,
                    kind,
                    ccx,
                    ccy,
                    float(control["radius"]),
                    self.preview_hover == (kind, index),
                    kind == "global" and bool(card.get("global")),
                    fg,
                    surface,
                    primary,
                    error,
                )

            footer_y = card["footer_y"]
            icon_name = str(client.get("icon") or "application-x-executable")
            app_icon = self._load_menu_icon(icon_name, 20)
            if app_icon is not None:
                self._draw_pixbuf_fit(cr, app_icon, (x + 10, footer_y + 4, 20, 20))
            title = str(client.get("title") or client.get("appid") or "Untitled")
            self._draw_pango_text(
                cr,
                title,
                x + 37,
                footer_y,
                card_w - 37 - 28,
                PREVIEW_FOOTER_HEIGHT,
                fg if focused else (fg[0], fg[1], fg[2], 0.86),
                size=10.5,
                weight="bold" if focused else "normal",
            )

    def on_preview_draw(self, _widget, cr) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        cr.paint()
        cr.restore()
        if self.preview_win is None:
            return False
        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)
        self.draw_preview(cr)
        return False

    def _queue_preview_draw(self) -> None:
        area = self.preview_area
        if area is not None and self.preview_win is not None:
            area.queue_draw()

    # ------------------------------------------------------------------
    # Pointer / card actions
    # ------------------------------------------------------------------

    def on_preview_enter(self, _widget, event) -> bool:
        if self.preview_win is None:
            return False
        self.preview_pointer_inside = True
        self.cancel_preview_close()
        panel = self.preview_panel
        if panel is not None:
            try:
                panel.cancel_hide_timer()
                panel.cancel_reveal_timer()
            except Exception:
                pass
        try:
            hit = self._preview_hit(float(event.x), float(event.y))
        except (AttributeError, TypeError, ValueError):
            hit = None
        if hit is not None:
            self.preview_hover = hit
            self._queue_preview_draw()
            self._focus_preview_hover(hit)
        return False

    def on_preview_leave(self, _widget, _event) -> bool:
        if self.preview_win is None:
            return False
        self.preview_pointer_inside = False
        self.preview_hover = None
        self.cancel_preview_focus()
        self.preview_focus_client_id = None
        self._queue_preview_draw()
        # Shrinking the preview after a card is closed can synthesize a leave
        # event under the stationary pointer; keep the remaining cards open.
        if time.monotonic() < float(
            getattr(self, "preview_suppress_leave_until", 0.0)
        ):
            return False
        if not self.context_menu_open:
            self.schedule_close_preview(200)
        return False

    def on_preview_motion(self, _widget, event) -> bool:
        if self.preview_win is None:
            return False
        hit = self._preview_hit(float(event.x), float(event.y))
        if hit != self.preview_hover:
            self.preview_hover = hit
            self._queue_preview_draw()
        self._focus_preview_hover(hit)
        return False

    def _preview_monitor_coords(self, event) -> tuple[float, float]:
        x = float(self.preview_left) + float(event.x)
        y = (
            float(self.preview_monitor_h)
            - float(self.preview_bottom)
            - float(self.preview_height)
            + float(event.y)
        )
        return x, y

    def on_preview_button(self, _widget, event) -> bool:
        if self.preview_win is None or event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        hit = self._preview_hit(float(event.x), float(event.y))
        if hit is None:
            return False
        _kind, index = hit
        if index < 0 or index >= len(self.preview_clients):
            return False
        client = self.preview_clients[index]
        client_id = client_window_id(client)
        if not isinstance(client_id, int):
            return False
        panel = self.preview_panel
        if event.button == 3:
            cursor_x, cursor_y = self._preview_monitor_coords(event)
            self.cancel_preview_close()
            if panel is not None:
                self.open_client_context_menu(
                    client_id,
                    panel,
                    cursor_x,
                    cursor_y,
                    preserve_preview=True,
                )
            return True
        if event.button == 2:
            self.close_client_middle(client_id)
            return True
        if event.button != 1:
            return False
        kind = hit[0]
        if kind == "global":
            self.close_preview()
            self.perform_client_action(client_id, "global")
            return True
        if kind == "floating":
            self.close_preview()
            self.perform_client_action(client_id, "float")
            return True
        if kind == "maximize":
            self.close_preview()
            self.perform_client_action(client_id, "maximize")
            return True
        if kind == "minimize":
            self.close_preview()
            self.perform_client_action(client_id, "minimize")
            return True
        if kind == "close":
            # Keep the preview open while other windows remain; the next
            # client refresh removes this card in place.
            self.perform_client_action(client_id, "close")
            return True
        self.close_preview()
        self.focus_client_by_id(client_id)
        return True
