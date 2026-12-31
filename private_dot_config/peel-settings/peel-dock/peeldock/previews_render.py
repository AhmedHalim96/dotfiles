"""Dock hover preview drawing and pointer interaction."""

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


class PreviewRenderMixin:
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
