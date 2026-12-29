"""Show/hide slide and hover magnification animation mixin."""

from __future__ import annotations

import math
import time

from gi.repository import GLib

from .render import ease_in_cubic, ease_out_cubic


class AnimationMixin:
    def cancel_hide_timer(self) -> None:
        if self.hide_timer_id is not None:
            try:
                GLib.source_remove(self.hide_timer_id)
            except Exception:
                pass
            self.hide_timer_id = None

    def cancel_reveal_timer(self) -> None:
        if self.reveal_timer_id is not None:
            try:
                GLib.source_remove(self.reveal_timer_id)
            except Exception:
                pass
            self.reveal_timer_id = None

    def schedule_reveal(self) -> None:
        if (
            self.empty
            or not self.dock["autohide"]
            or self.state not in ("hidden", "hiding")
            or self.reveal_timer_id is not None
        ):
            return
        delay_ms = max(0, int(round(self.dock["reveal_delay"] * 1000)))
        if delay_ms <= 0:
            self.start_show()
            return
        self.reveal_timer_id = GLib.timeout_add(delay_ms, self.reveal_timeout)

    def reveal_timeout(self) -> bool:
        self.reveal_timer_id = None
        if not self.running or self.empty or not self.dock["autohide"]:
            return False
        if not (self.trigger_hovered or self.pointer_inside):
            return False
        if self.state in ("hidden", "hiding"):
            self.start_show()
        return False

    def schedule_hide(self) -> None:
        if (
            not self.dock["autohide"]
            or self.state in ("hidden", "hiding")
            or self.app.context_menu_open
        ):
            return
        self.cancel_hide_timer()
        delay_ms = max(50, int(round(self.dock["hide_delay"] * 1000)))
        self.hide_timer_id = GLib.timeout_add(delay_ms, self.hide_timeout)

    def hide_timeout(self) -> bool:
        self.hide_timer_id = None
        if not self.dock["autohide"] or self.app.context_menu_open:
            return False
        if (
            self.app.preview_win is not None
            and self.app.preview_panel is self
        ):
            return False
        if self.pointer_inside or self.trigger_hovered:
            return False
        if self.state in ("hidden", "hiding"):
            return False
        self.start_hide()
        return False

    def stop_animation(self) -> None:
        if self.anim_id is not None:
            try:
                GLib.source_remove(self.anim_id)
            except Exception:
                pass
            self.anim_id = None

    def finish_item_transition(self, resize: bool = True) -> None:
        self.item_shifts.clear()
        self.shift_from.clear()
        self.panel_width_extra = 0.0
        self.panel_extra_from = 0.0
        if resize and self.win_w != self.settled_win_w:
            self.set_window_width(self.settled_win_w)
            self.resize_dock_window()
            self.last_input_rect = None
            self.update_hover()

    def ensure_animation(self) -> None:
        if self.anim_id is None and self.running:
            self.last_tick = time.monotonic()
            self.anim_id = GLib.timeout_add(16, self.animation_tick)

    def start_show(self) -> None:
        if self.empty or not self.dock["autohide"] or self.dock_win is None:
            return
        self.cancel_hide_timer()
        self.cancel_reveal_timer()
        now = time.monotonic()
        if self.state == "hidden":
            self.offset = float(self.max_offset)
            self.state = "showing"
            self.state_start = now
            self.state_from = float(self.max_offset)
            self.state_to = 0.0
            self.state_duration = 0.20
            self.dock_win.show_all()
            GLib.idle_add(self.after_show_map)
            self.ensure_animation()
            self.queue_draw()
        elif self.state == "hiding":
            remaining = max(0.0, 1.0 - self.offset / max(1.0, self.max_offset))
            self.state = "showing"
            self.state_start = now
            self.state_from = self.offset
            self.state_to = 0.0
            self.state_duration = max(0.06, 0.20 * remaining)
            self.ensure_animation()

    def after_show_map(self) -> bool:
        if self.running and self.dock_win is not None and self.state != "hidden":
            self.update_input_region()
        return False

    def start_hide(self) -> None:
        if self.state in ("hidden", "hiding"):
            return
        self.cancel_hide_timer()
        self.cancel_reveal_timer()
        self.cancel_preview_timer()
        self.cancel_hover_focus()
        self.app.close_preview_for_panel(self)
        self.pointer_inside = False
        self.pointer_x = None
        self.pointer_y = None
        self.hover_index = None
        now = time.monotonic()
        self.state = "hiding"
        self.state_start = now
        self.state_from = self.offset
        self.state_to = float(self.max_offset)
        self.state_duration = max(0.06, 0.18 * (1.0 - self.offset / max(1.0, self.max_offset)))
        self.ensure_animation()

    def animation_tick(self) -> bool:
        self.anim_id = None
        if not self.running:
            return False
        now = time.monotonic()
        delta = min(0.1, max(0.001, now - self.last_tick))
        self.last_tick = now
        active = False

        if self.state in ("showing", "hiding"):
            active = True
            progress = 1.0
            if self.state_duration > 0:
                progress = min(1.0, (now - self.state_start) / self.state_duration)
            if self.state == "showing":
                eased = ease_out_cubic(progress)
            else:
                eased = ease_in_cubic(progress)
            self.offset = self.state_from + (self.state_to - self.state_from) * eased
            if progress >= 1.0:
                self.offset = self.state_to
                if self.state == "showing":
                    self.state = "visible"
                else:
                    self.state = "hidden"
                    if self.dock_win is not None:
                        self.dock_win.hide()
                    if self.reveal_timer_id is None:
                        self.pointer_inside = False
                        self.trigger_hovered = False
                    self.hover_index = None
                    self.scales = {index: 1.0 for index in self.icon_indices()}
                    self.finish_item_transition()
                    active = False

        if self.state in ("hidden",):
            # Nothing else to animate while fully unmapped.
            if self.shift_from or self.win_w != self.settled_win_w:
                self.finish_item_transition()
            self.queue_draw()
            return False

        if self.shift_from:
            progress = 1.0
            if self.transition_duration > 0:
                progress = min(
                    1.0, (now - self.transition_start) / self.transition_duration
                )
            eased = ease_out_cubic(progress)
            remaining = 1.0 - eased
            self.item_shifts = {
                key: start * remaining
                for key, start in self.shift_from.items()
            }
            self.panel_width_extra = self.panel_extra_from * remaining
            if progress >= 1.0:
                self.finish_item_transition()
            else:
                active = True

        icon_indices = self.icon_indices()
        max_scale = self.metrics.get("max_scale", 1.0)
        radius = self.icon_size * 2.25
        if (
            self.state in ("showing", "visible")
            and self.pointer_inside
            and self.pointer_x is not None
            and self.dock["magnify"]
            and max_scale > 1.0
        ):
            target = {}
            for index in icon_indices:
                center = self.base_centers.get(index, self.win_w / 2.0)
                distance = abs(self.pointer_x - center)
                if distance < radius:
                    t = 1.0 - distance / radius
                    bump = t * t * (3.0 - 2.0 * t)
                    target[index] = 1.0 + (max_scale - 1.0) * bump
                else:
                    target[index] = 1.0
        else:
            target = {index: 1.0 for index in icon_indices}

        factor = 1.0 - math.exp(-delta / 0.055)
        for index in icon_indices:
            old = self.scales.get(index, 1.0)
            new = old + (target[index] - old) * factor
            if abs(new - target[index]) < 0.0008:
                new = target[index]
            if abs(new - old) > 1e-6:
                active = True
            self.scales[index] = new

        self.update_input_region()
        self.queue_draw()
        if active and self.running:
            self.anim_id = GLib.timeout_add(16, self.animation_tick)
        return False
