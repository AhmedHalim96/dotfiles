"""Interactive visual monitor-arrangement canvas for the Displays page."""

from __future__ import annotations

import math
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gtk, Pango, PangoCairo  # noqa: E402

from .display_geometry import display_rect, layout_bounds, snap_position

TRANSFORM_LABELS = {
    1: "90°",
    2: "180°",
    3: "270°",
    4: "Flipped",
    5: "Flipped 90°",
    6: "Flipped 180°",
    7: "Flipped 270°",
}


def _lookup_color(widget: Gtk.Widget, name: str, fallback):
    try:
        context = widget.get_style_context()
        found, rgba = context.lookup_color(name)
        if found:
            return (rgba.red, rgba.green, rgba.blue, rgba.alpha)
    except Exception:  # noqa: BLE001 - fall back to sensible defaults
        pass
    return fallback


def _mix(color_a, color_b, amount: float):
    amount = max(0.0, min(1.0, amount))
    return (
        color_a[0] * (1.0 - amount) + color_b[0] * amount,
        color_a[1] * (1.0 - amount) + color_b[1] * amount,
        color_a[2] * (1.0 - amount) + color_b[2] * amount,
        1.0,
    )


def _set_color(cr, color, alpha: float = 1.0) -> None:
    color_alpha = color[3] if len(color) > 3 else 1.0
    cr.set_source_rgba(
        color[0],
        color[1],
        color[2],
        max(0.0, min(1.0, alpha * color_alpha)),
    )


def _rounded_rect(cr, x: float, y: float, width: float, height: float, radius: float):
    radius = max(0.0, min(radius, width / 2.0, height / 2.0))
    if radius <= 0.5:
        cr.rectangle(x, y, width, height)
        return
    cr.new_sub_path()
    cr.arc(x + width - radius, y + radius, radius, -math.pi / 2.0, 0.0)
    cr.arc(x + width - radius, y + height - radius, radius, 0.0, math.pi / 2.0)
    cr.arc(x + radius, y + height - radius, radius, math.pi / 2.0, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 3.0 * math.pi / 2.0)
    cr.close_path()


def _make_layout(
    cr,
    text: str,
    size: float,
    bold: bool,
    width: float,
    ellipsize: bool = True,
):
    layout = PangoCairo.create_layout(cr)
    description = Pango.FontDescription.from_string("Sans")
    description.set_size(int(round(size * Pango.SCALE)))
    if bold:
        description.set_weight(Pango.Weight.BOLD)
    layout.set_font_description(description)
    layout.set_text(text, -1)
    layout.set_width(max(int(width), 1) * Pango.SCALE)
    layout.set_alignment(Pango.Alignment.CENTER)
    if ellipsize:
        layout.set_ellipsize(Pango.EllipsizeMode.END)
    return layout


def _display_details(display: dict) -> str:
    width = int(display.get("width") or 0)
    height = int(display.get("height") or 0)
    try:
        refresh = f"{float(display.get('refresh', 60)):g}"
    except (TypeError, ValueError):
        refresh = "60"
    try:
        scale = f"{float(display.get('scale', 1.0)):g}"
    except (TypeError, ValueError):
        scale = "1"
    parts = [
        f"{width}×{height} @ {refresh} Hz",
        f"{scale}×",
    ]
    try:
        rr = int(display.get("rr") or 0)
    except (TypeError, ValueError):
        rr = 0
    if rr in TRANSFORM_LABELS:
        parts.append(TRANSFORM_LABELS[rr])
    if display.get("vrr"):
        parts.append("VRR")
    if display.get("primary"):
        parts.append("Primary")
    details = " · ".join(parts)
    if not display.get("enabled", True):
        details = "Off · " + details
    return details


class MonitorArrangement(Gtk.DrawingArea):
    """A drag-and-drop preview of the current display arrangement.

    Displays are drawn proportionally to their logical size (resolution,
    scale and rotation) at their configured X/Y position.  Dragging a display
    moves it with edge/centre snapping; on release the page normalises the
    coordinates so they stay non-negative for XWayland.
    """

    def __init__(
        self,
        displays_provider: Callable[[], list[dict]],
        on_select: Callable[[str], None] | None = None,
        on_move: Callable[[str, int, int], None] | None = None,
        on_drag_end: Callable[[], None] | None = None,
    ):
        super().__init__()
        self._displays_provider = displays_provider
        self._on_select = on_select
        self._on_move = on_move
        self._on_drag_end = on_drag_end
        self.selected: str | None = None
        self._hover_name: str | None = None
        self._drag: dict | None = None
        self._frozen_view: tuple[float, float, float] | None = None
        self._view: tuple[float, float, float] | None = None
        self._guides: tuple[float | None, float | None] = (None, None)

        self.set_hexpand(True)
        self.set_content_height(236)
        self.set_tooltip_text(
            "Drag a display to move it. Edges and centres snap together."
        )
        self.set_draw_func(self._draw)

        click = Gtk.GestureClick.new()
        click.connect("pressed", self._on_click)
        self.add_controller(click)

        drag = Gtk.GestureDrag.new()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end_signal)
        try:
            drag.connect("cancel", self._on_drag_cancel)
        except TypeError:
            pass
        self.add_controller(drag)

        motion = Gtk.EventControllerMotion.new()
        motion.connect("motion", self._on_motion)
        try:
            motion.connect("leave", self._on_leave)
        except TypeError:
            pass
        self.add_controller(motion)

    # ---- Public API ----------------------------------------------------

    def set_selected(self, name: str | None) -> None:
        name = name or None
        if name != self.selected:
            self.selected = name
            self.queue_draw()

    # ---- Data & colour helpers ----------------------------------------

    def _displays(self) -> list[dict]:
        try:
            displays = self._displays_provider() or []
        except Exception:  # noqa: BLE001 - keep the canvas paint safe
            return []
        return [
            display
            for display in displays
            if isinstance(display, dict) and display.get("name")
        ]

    def _fg_color(self):
        try:
            color = self.get_color()
            return (color.red, color.green, color.blue, color.alpha)
        except Exception:  # noqa: BLE001
            return (0.9, 0.9, 0.92, 1.0)

    def _set_cursor(self, name: str | None) -> None:
        try:
            self.set_cursor_from_name(name)
        except Exception:  # noqa: BLE001 - cursor themes are optional
            pass

    def _compute_view(self, width: int, height: int, displays: list[dict]):
        padding_x = 22.0
        padding_y = 18.0
        if width <= 0 or height <= 0 or not displays:
            return (1.0, 0.0, 0.0)
        min_x, min_y, max_x, max_y = layout_bounds(displays)
        bbox_w = max(max_x - min_x, 1.0)
        bbox_h = max(max_y - min_y, 1.0)
        available_w = max(width - 2.0 * padding_x, 24.0)
        available_h = max(height - 2.0 * padding_y, 24.0)
        scale = max(min(available_w / bbox_w, available_h / bbox_h), 1e-6)
        total_w = bbox_w * scale
        total_h = bbox_h * scale
        offset_x = (width - total_w) / 2.0 - min_x * scale
        offset_y = (height - total_h) / 2.0 - min_y * scale
        return (scale, offset_x, offset_y)

    @staticmethod
    def _screen_rect(display: dict, view):
        scale, offset_x, offset_y = view
        x, y, width, height = display_rect(display)
        return (
            offset_x + x * scale,
            offset_y + y * scale,
            width * scale,
            height * scale,
        )

    def _draw_order(self, displays: list[dict]) -> list[dict]:
        selected = [
            display for display in displays if display.get("name") == self.selected
        ]
        others = [
            display for display in displays if display.get("name") != self.selected
        ]
        return others + selected

    def _display_at(self, px: float, py: float, displays=None, view=None) -> str | None:
        display_list = displays if displays is not None else self._displays()
        if not display_list:
            return None
        if view is None:
            if self._drag and self._frozen_view is not None:
                view = self._frozen_view
            else:
                view = self._compute_view(
                    self.get_width(), self.get_height(), display_list
                )
        for display in reversed(self._draw_order(display_list)):
            sx, sy, sw, sh = self._screen_rect(display, view)
            if sx <= px <= sx + sw and sy <= py <= sy + sh:
                return str(display.get("name"))
        return None

    # ---- Painting ------------------------------------------------------

    def _draw(self, _area, cr, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            return
        displays = self._displays()
        if self._drag and self._frozen_view is not None:
            view = self._frozen_view
        else:
            view = self._compute_view(width, height, displays)
            self._view = view

        foreground = self._fg_color()
        accent = _lookup_color(
            self, "accent_bg_color", (0.35, 0.65, 0.95, 1.0)
        )
        card = _lookup_color(
            self, "card_bg_color", (0.16, 0.16, 0.18, 1.0)
        )
        self._draw_grid(cr, width, height, foreground)
        if not displays:
            self._draw_empty_state(cr, width, height, foreground)
            return

        for display in self._draw_order(displays):
            self._draw_display(cr, display, view, foreground, accent, card)

        scale, offset_x, offset_y = view
        guide_x, guide_y = self._guides
        cr.save()
        cr.set_line_width(1.2)
        cr.set_dash([4.0, 4.0])
        _set_color(cr, accent, 0.85)
        if guide_x is not None:
            sx = offset_x + guide_x * scale
            if 0.0 <= sx <= width:
                cr.move_to(sx, 3.0)
                cr.line_to(sx, height - 3.0)
                cr.stroke()
        if guide_y is not None:
            sy = offset_y + guide_y * scale
            if 0.0 <= sy <= height:
                cr.move_to(3.0, sy)
                cr.line_to(width - 3.0, sy)
                cr.stroke()
        cr.restore()

    def _draw_grid(self, cr, width: int, height: int, foreground) -> None:
        _set_color(cr, foreground, 0.05)
        step = 24
        y = 12
        while y < height - 8:
            x = 12
            while x < width - 8:
                cr.arc(x, y, 1.0, 0.0, 2.0 * math.pi)
                cr.fill()
                x += step
            y += step

    def _draw_empty_state(
        self, cr, width: int, height: int, foreground
    ) -> None:
        layout = _make_layout(
            cr,
            "No connected displays detected — press Rescan",
            10.0,
            False,
            max(width - 40.0, 60.0),
            ellipsize=False,
        )
        _width, text_height = layout.get_pixel_size()
        _set_color(cr, foreground, 0.55)
        cr.move_to(20.0, max((height - text_height) / 2.0, 8.0))
        PangoCairo.show_layout(cr, layout)

    def _draw_display(
        self,
        cr,
        display: dict,
        view,
        foreground,
        accent,
        card,
    ) -> None:
        raw_x, raw_y, raw_w, raw_h = self._screen_rect(display, view)
        if raw_w <= 1.0 or raw_h <= 1.0:
            return
        gap = min(2.0, raw_w / 8.0, raw_h / 8.0)
        x = raw_x + gap
        y = raw_y + gap
        width = max(raw_w - 2.0 * gap, 1.0)
        height = max(raw_h - 2.0 * gap, 1.0)
        radius = min(10.0, width / 5.0, height / 5.0)

        name = str(display.get("name") or "")
        enabled = bool(display.get("enabled", True))
        selected = name == self.selected
        hovered = name == self._hover_name

        if not enabled:
            fill = _mix(card, foreground, 0.04)
            fill_alpha = 0.8
            border = foreground
            border_alpha = 0.32
            border_width = 1.3
            text_alpha = 0.55
            dashed = True
        elif selected:
            fill = _mix(card, accent, 0.30)
            fill_alpha = 1.0
            border = accent
            border_alpha = 1.0
            border_width = 2.5
            text_alpha = 1.0
            dashed = False
        elif hovered:
            fill = _mix(card, accent, 0.22)
            fill_alpha = 1.0
            border = accent
            border_alpha = 0.85
            border_width = 1.9
            text_alpha = 0.98
            dashed = False
        else:
            fill = _mix(card, accent, 0.16)
            fill_alpha = 1.0
            border = accent
            border_alpha = 0.55
            border_width = 1.4
            text_alpha = 0.95
            dashed = False

        _rounded_rect(cr, x, y, width, height, radius)
        _set_color(cr, fill, fill_alpha)
        cr.fill_preserve()
        _set_color(cr, border, border_alpha)
        cr.set_line_width(border_width)
        if dashed:
            cr.set_dash([4.0, 3.0])
        cr.stroke()
        if dashed:
            cr.set_dash([])

        if width >= 30.0 and height >= 20.0:
            padding = 8.0
            inner_width = max(width - 2.0 * padding, 4.0)
            name_size = 9.5 if height >= 48.0 else 8.5
            name_layout = _make_layout(cr, name, name_size, True, inner_width)
            _name_w, name_height = name_layout.get_pixel_size()
            detail_layout = None
            detail_height = 0.0
            if height >= 42.0:
                details = _display_details(display)
                if details:
                    detail_layout = _make_layout(
                        cr, details, 8.0, False, inner_width
                    )
                    _detail_w, detail_height = detail_layout.get_pixel_size()
            gap_height = 2.0 if detail_layout is not None else 0.0
            total_height = name_height + detail_height + gap_height
            if total_height > height - 8.0:
                detail_layout = None
                gap_height = 0.0
                total_height = name_height
            if name_height <= height - 4.0:
                text_y = y + max((height - total_height) / 2.0, 2.0)
                cr.save()
                _rounded_rect(cr, x, y, width, height, radius)
                cr.clip()
                _set_color(cr, foreground, text_alpha)
                cr.move_to(x + padding, text_y)
                PangoCairo.show_layout(cr, name_layout)
                if detail_layout is not None:
                    _set_color(cr, foreground, text_alpha * 0.72)
                    cr.move_to(x + padding, text_y + name_height + gap_height)
                    PangoCairo.show_layout(cr, detail_layout)
                cr.restore()

        if enabled and display.get("primary"):
            cr.arc(x + width - 10.0, y + 10.0, 3.0, 0.0, 2.0 * math.pi)
            _set_color(cr, accent, 1.0)
            cr.fill()

    # ---- Pointer interaction ------------------------------------------

    def _on_click(self, _gesture, _n_press, x: float, y: float) -> None:
        name = self._display_at(x, y)
        if not name:
            if not self._displays():
                self.set_selected(None)
            return
        self.set_selected(name)
        if self._on_select is not None:
            self._on_select(name)

    def _on_drag_begin(self, _gesture, start_x: float, start_y: float) -> None:
        displays = self._displays()
        view = self._compute_view(self.get_width(), self.get_height(), displays)
        self._view = view
        name = self._display_at(start_x, start_y, displays, view)
        if not name:
            self._drag = None
            return
        self.set_selected(name)
        if self._on_select is not None:
            self._on_select(name)
        display = next(
            (item for item in displays if item.get("name") == name), None
        )
        if display is None:
            self._drag = None
            return
        x, y, width, height = display_rect(display)
        self._drag = {
            "name": name,
            "orig_x": x,
            "orig_y": y,
            "width": width,
            "height": height,
            "view_scale": view[0] or 1.0,
            "moved": False,
            "last_x": None,
            "last_y": None,
        }
        self._frozen_view = view
        self._guides = (None, None)
        self._set_cursor("grabbing")
        self.queue_draw()

    def _update_drag(self, offset_x: float, offset_y: float) -> None:
        drag = self._drag
        if not drag:
            return
        displays = self._displays()
        scale = drag["view_scale"] or 1.0
        candidate_x = drag["orig_x"] + offset_x / scale
        candidate_y = drag["orig_y"] + offset_y / scale
        others = [
            item for item in displays if item.get("name") != drag["name"]
        ]
        threshold = 10.0 / scale
        snapped_x, snapped_y, guide_x, guide_y = snap_position(
            candidate_x,
            candidate_y,
            drag["width"],
            drag["height"],
            others,
            threshold,
        )
        self._guides = (guide_x, guide_y)
        new_x = int(round(snapped_x))
        new_y = int(round(snapped_y))
        if new_x != drag["last_x"] or new_y != drag["last_y"]:
            drag["last_x"] = new_x
            drag["last_y"] = new_y
            if self._on_move is not None:
                self._on_move(drag["name"], new_x, new_y)
        self.queue_draw()

    def _on_drag_update(self, _gesture, offset_x: float, offset_y: float) -> None:
        if not self._drag:
            return
        self._drag["moved"] = True
        self._update_drag(offset_x, offset_y)

    def _on_drag_end_signal(
        self, _gesture, offset_x: float, offset_y: float
    ) -> None:
        drag = self._drag
        if not drag:
            self._frozen_view = None
            self._guides = (None, None)
            self.queue_draw()
            return
        if abs(offset_x) > 0.01 or abs(offset_y) > 0.01:
            drag["moved"] = True
        self._update_drag(offset_x, offset_y)
        moved = bool(drag.get("moved"))
        self._drag = None
        self._frozen_view = None
        self._guides = (None, None)
        self._set_cursor("grab" if self._hover_name else None)
        self.queue_draw()
        if moved and self._on_drag_end is not None:
            self._on_drag_end()

    def _on_drag_cancel(self, *_args) -> None:
        drag = self._drag
        moved = bool(drag and drag.get("moved"))
        self._drag = None
        self._frozen_view = None
        self._guides = (None, None)
        self._set_cursor("grab" if self._hover_name else None)
        self.queue_draw()
        if moved and self._on_drag_end is not None:
            self._on_drag_end()

    def _on_motion(self, _controller, x: float, y: float) -> None:
        if self._drag:
            return
        name = self._display_at(x, y)
        if name != self._hover_name:
            self._hover_name = name
            self._set_cursor("grab" if name else None)
            self.queue_draw()

    def _on_leave(self, _controller) -> None:
        if self._drag:
            return
        if self._hover_name is not None:
            self._hover_name = None
            self._set_cursor(None)
            self.queue_draw()
