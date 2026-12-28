"""Geometry, layout, icon loading and Cairo rendering mixin."""

from __future__ import annotations

import math
from pathlib import Path

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gtk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, PangoCairo

from peelgen.dock_clients import (
    dock_item_identity,
    dock_row_positions,
    window_count_badge_text,
)

def ease_out_cubic(value: float) -> float:
    return 1.0 - (1.0 - value) ** 3


def ease_in_cubic(value: float) -> float:
    return value ** 3


def rounded_rect(cr, x, y, width, height, radius):
    radius = max(0.0, min(radius, width / 2.0, height / 2.0))
    cr.new_sub_path()
    cr.arc(x + width - radius, y + radius, radius, -math.pi / 2.0, 0)
    cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2.0)
    cr.arc(x + radius, y + height - radius, radius, math.pi / 2.0, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 3.0 * math.pi / 2.0)
    cr.close_path()


def set_rgba(cr, color, alpha=None):
    red, green, blue, base_alpha = color
    cr.set_source_rgba(red, green, blue, base_alpha if alpha is None else alpha)


class RenderMixin:
    def compute_metrics(self, monitor_width: int) -> None:
        icon = self.dock["icon_size"]
        self.icon_size = icon
        max_scale = self.dock["magnify_scale"] if self.dock["magnify"] else 1.0
        max_scale = max(1.0, max_scale)
        gap = max(4, round(icon * 0.24))
        hpad = max(10, round(icon * 0.26))
        sep_margin = max(6, round(icon * 0.18))
        sep_width = 1 + 2 * sep_margin
        top_pad = max(6, round(icon * 0.17))
        bottom_pad = max(10, round(icon * 0.33))
        panel_h = icon + top_pad + bottom_pad
        bottom_gap = max(6, round(icon * 0.16))
        shadow_x = max(10, round(icon * 0.34))
        shadow_top = max(10, round(icon * 0.32))
        max_extra = round(icon * (max(1.0, max_scale) - 1.0)) + 2
        panel_top = shadow_top + max_extra
        win_h = panel_top + panel_h + bottom_gap

        items = self.items()
        base_widths = [
            sep_width if item.get("type") == "separator" else icon for item in items
        ]
        base_row = sum(base_widths) + gap * max(0, len(items) - 1)
        max_widths = [
            sep_width if item.get("type") == "separator" else icon * max_scale
            for item in items
        ]
        max_row = sum(max_widths) + gap * max(0, len(items) - 1)
        available = max(1, monitor_width - 2 * shadow_x)
        max_panel_w = min(max_row + 2 * hpad, available)
        min_panel_w = min(base_row + 2 * hpad, available)
        win_w = int(math.ceil(max(max_panel_w, min_panel_w) + 2 * shadow_x))
        win_w = max(1, min(win_w, monitor_width))

        self.metrics = {
            "icon": icon,
            "max_scale": max_scale,
            "gap": gap,
            "hpad": hpad,
            "sep_width": sep_width,
            "top_pad": top_pad,
            "bottom_pad": bottom_pad,
            "panel_h": panel_h,
            "bottom_gap": bottom_gap,
            "shadow_x": shadow_x,
            "shadow_top": shadow_top,
            "panel_top": panel_top,
            "max_extra": max_extra,
        }
        self.win_w = win_w
        self.settled_win_w = win_w
        self.win_h = win_h
        self.monitor_width = monitor_width
        self.left_margin = max(0, (monitor_width - win_w) // 2)
        self.max_offset = float(panel_h + bottom_gap)
        self.icon_bottom_base = float(panel_top + top_pad + icon)
        self._compute_base_positions()

    def _compute_base_positions(self) -> None:
        items = self.items()
        metrics = self.metrics
        if not metrics:
            self.base_centers = {}
            self.base_intervals = {}
            return
        icon = self.icon_size
        gap = metrics["gap"]
        sep_width = metrics["sep_width"]
        base_widths = [
            sep_width if item.get("type") == "separator" else icon
            for item in items
        ]
        base_row = sum(base_widths) + gap * max(0, len(items) - 1)
        centers: dict[int, float] = {}
        intervals: dict[int, tuple[float, float]] = {}
        cursor = (self.win_w - base_row) / 2.0
        for index, width in enumerate(base_widths):
            centers[index] = cursor + width / 2.0
            intervals[index] = (cursor, cursor + width)
            cursor += width + gap
        self.base_centers = centers
        self.base_intervals = intervals

    def set_window_width(self, width: float) -> None:
        self.win_w = max(1, min(int(round(width)), max(1, self.monitor_width)))
        self.left_margin = max(0, (self.monitor_width - self.win_w) // 2)
        self._compute_base_positions()

    def icon_indices(self) -> list[int]:
        return [
            index
            for index, item in enumerate(self.items())
            if item.get("type") != "separator"
        ]

    def compute_layout(self, offset: float) -> dict:
        metrics = self.metrics
        items = self.items()
        gap = metrics["gap"]
        widths = [
            float(metrics["sep_width"])
            if item.get("type") == "separator"
            else float(self.icon_size)
            for item in items
        ]
        shifts: dict[int, float] = {}
        if self.item_shifts:
            for index, item in enumerate(items):
                shift = self.item_shifts.get(dock_item_identity(item), 0.0)
                if shift:
                    shifts[index] = shift
        row_w, raw_entries = dock_row_positions(self.win_w, widths, gap, shifts)
        panel_w = min(row_w + 2 * metrics["hpad"], float(self.win_w))
        if self.panel_width_extra:
            panel_w = max(
                1.0,
                min(float(self.win_w), panel_w + float(self.panel_width_extra)),
            )
        panel_x = (self.win_w - panel_w) / 2.0
        panel_top = metrics["panel_top"] + offset
        panel_bottom = panel_top + metrics["panel_h"]
        icon_bottom = self.icon_bottom_base + offset
        entries = []
        for entry in raw_entries:
            index = entry["index"]
            entry["scale"] = self.scales.get(index, 1.0)
            entries.append(entry)
        return {
            "row_w": row_w,
            "panel_x": panel_x,
            "panel_w": panel_w,
            "panel_top": panel_top,
            "panel_bottom": panel_bottom,
            "icon_bottom": icon_bottom,
            "entries": entries,
        }

    def item_top(self, index: int, layout: dict) -> float:
        item = self.items()[index]
        if item.get("type") == "separator":
            return layout["panel_top"]
        entry = layout["entries"][index]
        return layout["icon_bottom"] - self.icon_size * entry["scale"]

    def hit_test(self, x: float, y: float, layout: dict) -> int | None:
        for entry in layout["entries"]:
            index = entry["index"]
            top = self.item_top(index, layout)
            if (
                entry["x0"] <= x <= entry["x1"]
                and top - 4.0 <= y <= layout["panel_bottom"] + 2.0
            ):
                return index
        return None

    def update_hover(self) -> None:
        if not self.pointer_inside or self.pointer_x is None or self.pointer_y is None:
            self.hover_index = None
            return
        layout = self.compute_layout(self.offset)
        self.hover_index = self.hit_test(self.pointer_x, self.pointer_y, layout)

    def load_pixbuf(self, icon_name: str):
        scale_factor = 1
        if self.monitor is not None:
            try:
                scale_factor = max(1, self.monitor.get_scale_factor())
            except Exception:
                scale_factor = 1
        pixel = int(
            round(self.icon_size * max(1.0, self.metrics.get("max_scale", 1.0)) * scale_factor)
        )
        pixel = max(64, min(256, pixel))
        icon_name = (icon_name or "application-x-executable").strip()
        key = (icon_name, pixel)
        if key in self.pixbuf_cache:
            return self.pixbuf_cache[key]

        pixbuf = None
        if icon_name.startswith(("/", "~")):
            path = Path(icon_name).expanduser()
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(
                    str(path), pixel, pixel
                )
            except GLib.Error:
                pixbuf = None
        else:
            info = self.icon_theme.lookup_icon(
                icon_name, pixel, Gtk.IconLookupFlags.FORCE_SIZE
            )
            if info is not None:
                try:
                    pixbuf = info.load_icon()
                except GLib.Error:
                    pixbuf = None
        if pixbuf is None and icon_name != "application-x-executable":
            info = self.icon_theme.lookup_icon(
                "application-x-executable", pixel, Gtk.IconLookupFlags.FORCE_SIZE
            )
            if info is not None:
                try:
                    pixbuf = info.load_icon()
                except GLib.Error:
                    pixbuf = None
        self.pixbuf_cache[key] = pixbuf
        return pixbuf

    def icon_for_item(self, index: int):
        if index in self.icon_cache:
            return self.icon_cache[index]
        item = self.items()[index]
        name = "application-x-executable"
        if item.get("type") == "app":
            entry = self.entries.get(item.get("id", ""))
            if entry is not None and entry.icon:
                name = entry.icon
        elif item.get("type") == "command":
            name = item.get("icon") or "application-x-executable"
        elif item.get("type") == "client":
            name = item.get("icon") or "application-x-executable"
        pixbuf = self.load_pixbuf(name)
        self.icon_cache[index] = pixbuf
        return pixbuf

    def queue_draw(self) -> None:
        if self.dock_area is not None and self.dock_win is not None and self.dock_win.get_visible():
            self.dock_area.queue_draw()

    def on_trigger_draw(self, _widget, cr):
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        cr.paint()
        cr.restore()
        return False

    def draw_shadow(self, cr, layout: dict) -> None:
        color = self.colors["dock_shadow"]
        red, green, blue, base_alpha = color
        x = layout["panel_x"]
        y = layout["panel_top"]
        width = layout["panel_w"]
        height = self.metrics["panel_h"]
        radius = min(18.0, height * 0.28)
        for step in range(10, 0, -1):
            spread = step * 1.25
            alpha = base_alpha * 0.16 * (1.0 - step / 11.0) ** 1.4
            if alpha <= 0.002:
                continue
            rounded_rect(
                cr,
                x - spread,
                y - spread * 0.35 + 2.0,
                width + spread * 2.0,
                height + spread * 0.9 + 2.0,
                radius + spread,
            )
            cr.set_source_rgba(red, green, blue, alpha)
            cr.fill()

    def draw_window_count_badge(self, cr, item: dict, ix: float, iy: float, draw_size: float) -> None:
        """Draw a compact count badge on grouped app icons."""
        count = item.get("window_count")
        if not count:
            windows = item.get("windows")
            if isinstance(windows, list):
                count = len(windows)
        text = window_count_badge_text(count)
        if not text:
            return

        layout = PangoCairo.create_layout(cr)
        desc = Pango.FontDescription()
        desc.set_family("Sans")
        desc.set_weight(Pango.Weight.BOLD)
        desc.set_absolute_size(max(8.0, draw_size * 0.20) * Pango.SCALE)
        layout.set_font_description(desc)
        layout.set_text(text, -1)
        text_w, text_h = layout.get_pixel_size()
        text_w = max(1, text_w)
        text_h = max(1, text_h)

        pad = max(1.0, draw_size * 0.02)
        pill_h = max(text_h + draw_size * 0.10, draw_size * 0.30)
        pill_w = max(pill_h, text_w + 2.0 * max(4.0, draw_size * 0.08))
        x = ix + draw_size + pad - pill_w
        y = iy - pad
        radius = pill_h / 2.0

        background = self.colors.get(
            "dock_background", (0.1, 0.1, 0.1, 1.0)
        )
        contrast = (background[0], background[1], background[2], 1.0)

        rounded_rect(cr, x, y, pill_w, pill_h, radius)
        set_rgba(cr, self.colors["dock_indicator"])
        cr.fill_preserve()
        cr.set_source_rgba(*contrast)
        cr.set_line_width(max(1.1, draw_size * 0.025))
        cr.stroke()

        cr.set_source_rgba(*contrast)
        cr.move_to(
            x + (pill_w - text_w) / 2.0,
            y + (pill_h - text_h) / 2.0,
        )
        PangoCairo.show_layout(cr, layout)

    def on_dock_draw(self, _widget, cr):
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.0)
        cr.paint()
        cr.restore()

        if self.state == "hidden":
            return False

        layout = self.compute_layout(self.offset)
        if self.offset >= self.max_offset - 0.01:
            return False

        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)
        self.draw_shadow(cr, layout)

        metrics = self.metrics
        radius = min(18.0, metrics["panel_h"] * 0.28)
        x = layout["panel_x"]
        y = layout["panel_top"]
        width = layout["panel_w"]
        height = metrics["panel_h"]

        rounded_rect(cr, x, y, width, height, radius)
        set_rgba(cr, self.colors["dock_background"])
        cr.fill_preserve()
        set_rgba(cr, self.colors["dock_border"])
        cr.set_line_width(1.2)
        cr.stroke()

        # A faint top highlight gives the floating panel a crisp Peel edge.
        cr.save()
        rounded_rect(cr, x + 1.0, y + 1.0, max(0.0, width - 2.0), height, radius)
        cr.clip()
        cr.move_to(x + radius, y + 1.4)
        cr.line_to(x + width - radius, y + 1.4)
        set_rgba(cr, self.colors["dock_highlight"])
        cr.set_line_width(1.0)
        cr.stroke()
        cr.restore()

        items = self.items()
        icon = self.icon_size
        hovered = self.hover_index if self.pointer_inside else None
        entries = list(layout["entries"])
        if any(abs(entry.get("shift", 0.0)) > 0.1 for entry in entries):
            entries.sort(
                key=lambda entry: 1
                if abs(entry.get("shift", 0.0)) > 0.1
                else 0
            )
        for entry in entries:
            index = entry["index"]
            if index >= len(items):
                continue
            item = items[index]
            if item.get("type") == "separator":
                cx = entry["center"]
                top = layout["panel_top"] + metrics["top_pad"] + icon * 0.14
                bottom = layout["panel_bottom"] - metrics["bottom_pad"] - 1.0
                cr.set_line_width(1.0)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                set_rgba(cr, self.colors["dock_separator"])
                cr.move_to(cx, top)
                cr.line_to(cx, bottom)
                cr.stroke()
                continue

            scale = entry["scale"]
            draw_size = icon * scale
            ix = entry["center"] - draw_size / 2.0
            iy = layout["icon_bottom"] - draw_size

            pad = max(4.0, icon * 0.11)
            radius_icon = max(8.0, icon * 0.24) * scale
            matches = self.item_matches.get(
                item.get("source_index", index)
            ) or []
            item_focused = bool(item.get("focused")) or any(
                match.get("is_focused")
                or match.get("id") == self.app.focused_client_id
                for match in matches
            )
            if item_focused:
                rounded_rect(
                    cr,
                    ix - pad,
                    iy - pad,
                    draw_size + 2 * pad,
                    draw_size + 2 * pad,
                    radius_icon,
                )
                set_rgba(cr, self.colors["dock_indicator"], 0.12)
                cr.fill_preserve()
                set_rgba(cr, self.colors["dock_indicator"], 0.32)
                cr.set_line_width(1.0)
                cr.stroke()

            if hovered == index:
                rounded_rect(
                    cr,
                    ix - pad,
                    iy - pad,
                    draw_size + 2 * pad,
                    draw_size + 2 * pad,
                    radius_icon,
                )
                set_rgba(cr, self.colors["dock_hover"])
                cr.fill_preserve()
                set_rgba(cr, self.colors["dock_hover_border"])
                cr.set_line_width(1.0)
                cr.stroke()

            pixbuf = self.icon_for_item(index)
            icon_alpha = (
                0.55
                if item.get("type") == "client" and item.get("minimized")
                else 1.0
            )
            if pixbuf is not None:
                pbw = pixbuf.get_width()
                pbh = pixbuf.get_height()
                if pbw > 0 and pbh > 0:
                    cr.save()
                    cr.translate(ix, iy)
                    cr.scale(draw_size / pbw, draw_size / pbh)
                    Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0.0, 0.0)
                    try:
                        cr.get_source().set_filter(cairo.FILTER_GOOD)
                    except Exception:
                        pass
                    cr.rectangle(0.0, 0.0, pbw, pbh)
                    if icon_alpha < 1.0:
                        cr.clip()
                        cr.paint_with_alpha(icon_alpha)
                    else:
                        cr.fill()
                    cr.restore()
            else:
                rounded_rect(cr, ix, iy, draw_size, draw_size, max(8.0, icon * 0.22))
                set_rgba(cr, self.colors["dock_secondary"], 0.75 * icon_alpha)
                cr.fill()

            self.draw_window_count_badge(cr, item, ix, iy, draw_size)

            if item.get("type") == "client":
                if self.dock["running_dots"]:
                    dot_y = layout["panel_bottom"] - metrics["bottom_pad"] * 0.56
                    if item.get("focused"):
                        bar_w = max(6.0, icon * 0.26)
                        bar_h = max(2.4, icon * 0.055)
                        rounded_rect(
                            cr,
                            entry["center"] - bar_w / 2.0,
                            dot_y - bar_h / 2.0,
                            bar_w,
                            bar_h,
                            bar_h / 2.0,
                        )
                        set_rgba(cr, self.colors["dock_indicator"])
                        cr.fill()
                    else:
                        dot_radius = max(1.8, icon * 0.045)
                        cr.arc(
                            entry["center"],
                            dot_y,
                            dot_radius,
                            0.0,
                            2.0 * math.pi,
                        )
                        set_rgba(cr, self.colors["dock_indicator"], 0.55)
                        cr.fill()
            elif self.dock["running_dots"]:
                if matches:
                    dot_y = layout["panel_bottom"] - metrics["bottom_pad"] * 0.56
                    if item_focused:
                        bar_w = max(6.0, icon * 0.26)
                        bar_h = max(2.4, icon * 0.055)
                        rounded_rect(
                            cr,
                            entry["center"] - bar_w / 2.0,
                            dot_y - bar_h / 2.0,
                            bar_w,
                            bar_h,
                            bar_h / 2.0,
                        )
                        set_rgba(cr, self.colors["dock_indicator"])
                        cr.fill()
                    else:
                        dot_radius = max(1.8, icon * 0.045)
                        cr.arc(
                            entry["center"],
                            dot_y,
                            dot_radius,
                            0.0,
                            2.0 * math.pi,
                        )
                        set_rgba(cr, self.colors["dock_indicator"], 0.86)
                        cr.fill()

        self.update_input_region(layout)
        return False

    def update_input_region(self, layout: dict | None = None) -> None:
        if (
            self.dock_win is None
            or self.state == "hidden"
            or not self.dock_win.get_realized()
        ):
            return
        if layout is None:
            layout = self.compute_layout(self.offset)
        top = layout["panel_top"]
        items = self.items()
        for entry in layout["entries"]:
            index = entry["index"]
            if index >= len(items):
                continue
            if items[index].get("type") != "separator":
                top = min(top, layout["icon_bottom"] - self.icon_size * entry["scale"])
        x = int(math.floor(layout["panel_x"] - 2.0))
        y = max(0, int(math.floor(top - 4.0)))
        width = int(math.ceil(layout["panel_w"] + 4.0))
        bottom = min(self.win_h, int(math.ceil(layout["panel_bottom"] + 2.0)))
        if width <= 0 or bottom <= y:
            return
        rect = (x, y, width, bottom - y)
        if rect == self.last_input_rect:
            return
        self.last_input_rect = rect
        try:
            region = cairo.Region(cairo.RectangleInt(*rect))
            self.dock_win.input_shape_combine_region(None)
            self.dock_win.input_shape_combine_region(region)
        except Exception:
            # Input shaping is an optimisation; never break drawing because of it.
            pass
