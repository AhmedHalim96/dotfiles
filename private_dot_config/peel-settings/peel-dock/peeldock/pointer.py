"""Pointer and trigger event handling mixin."""

from __future__ import annotations

from gi.repository import Gdk


class PointerMixin:
    def on_dock_allocate(self, _widget, allocation) -> None:
        # Layer-shell should give us exactly the configured size; keep the
        # cached values honest if a compositor allocates a different one.
        if allocation.width > 0 and allocation.width != self.win_w:
            self.win_w = allocation.width
            self.left_margin = max(0, (self.monitor_width - self.win_w) // 2)

    def pointer_position(self, event) -> tuple[float, float]:
        return float(event.x), float(event.y)

    def on_dock_enter(self, _widget, event):
        if self.destroying:
            return False
        self.pointer_inside = True
        self.pointer_x, self.pointer_y = self.pointer_position(event)
        self.cancel_hide_timer()
        self.app.cancel_preview_close()
        self.schedule_reveal()
        self.update_hover()
        self.schedule_hover_focus()
        self.schedule_hover_preview()
        self.ensure_animation()
        self.queue_draw()
        return False

    def on_dock_motion(self, _widget, event):
        if self.destroying:
            return False
        self.pointer_inside = True
        self.pointer_x, self.pointer_y = self.pointer_position(event)
        self.cancel_hide_timer()
        self.app.cancel_preview_close()
        self.schedule_reveal()
        self.update_hover()
        self.schedule_hover_focus()
        self.schedule_hover_preview()
        self.ensure_animation()
        self.queue_draw()
        return False

    def on_dock_leave(self, _widget, event):
        if self.destroying:
            return False
        preview_for_this = (
            self.app.preview_win is not None and self.app.preview_panel is self
        )
        if not preview_for_this and event.detail in (
            Gdk.NotifyType.INFERIOR,
            Gdk.NotifyType.ANCESTOR,
        ):
            return False
        self.pointer_inside = False
        self.pointer_x = None
        self.pointer_y = None
        self.hover_index = None
        self.cancel_preview_timer()
        self.cancel_hover_focus()
        if preview_for_this:
            self.app.schedule_close_preview(220)
        self.ensure_animation()
        if not self.trigger_hovered:
            self.cancel_reveal_timer()
            if self.dock["autohide"]:
                self.schedule_hide()
        self.queue_draw()
        return False

    def on_dock_button(self, _widget, event):
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        if self.state not in ("visible", "showing") or self.pointer_inside is False:
            return False
        self.cancel_hover_focus()
        if event.button == 3:
            layout = self.compute_layout(self.offset)
            index = self.hit_test(float(event.x), float(event.y), layout)
            if index is None:
                return False
            windows = self.item_windows(index)
            if not windows:
                return False
            representative = next(
                (window for window in windows if window.get("focused")),
                windows[0],
            )
            client_id = representative.get("client_id")
            if not isinstance(client_id, int):
                return False
            geometry = self.monitor.get_geometry()
            monitor_height = float(geometry.height or self.win_h)
            cursor_x = float(self.left_margin) + float(event.x)
            cursor_y = monitor_height - float(self.win_h) + float(event.y)
            self.cancel_preview_timer()
            self.app.open_client_context_menu(
                client_id, self, cursor_x, cursor_y
            )
            return True
        layout = self.compute_layout(self.offset)
        index = self.hit_test(float(event.x), float(event.y), layout)
        if index is None:
            return False
        items = self.items()
        if index >= len(items):
            return False
        item = items[index]
        if event.button == 2:
            if item.get("type") != "client":
                return False
            client_id = item.get("client_id")
            if isinstance(client_id, int):
                self.app.close_client_middle(client_id)
                return True
            return False
        if event.button != 1:
            return False
        self.app.close_preview(schedule_panel_hide=False)
        self.activate_item(index)
        return True

    def on_trigger_enter(self, _widget, _event):
        if self.destroying:
            return False
        self.trigger_hovered = True
        self.cancel_hide_timer()
        self.schedule_reveal()
        return False

    def on_trigger_motion(self, _widget, _event):
        if self.destroying:
            return False
        self.trigger_hovered = True
        self.cancel_hide_timer()
        self.schedule_reveal()
        return False

    def on_trigger_leave(self, _widget, event):
        if self.destroying:
            return False
        if event.detail in (
            Gdk.NotifyType.INFERIOR,
            Gdk.NotifyType.ANCESTOR,
        ):
            return False
        self.trigger_hovered = False
        if not self.pointer_inside:
            self.cancel_reveal_timer()
            if self.app.preview_panel is self:
                self.app.schedule_close_preview(220)
        if self.dock["autohide"] and not self.pointer_inside and self.state not in ("hidden", "hiding"):
            self.schedule_hide()
        return False

    def on_trigger_button(self, _widget, _event):
        if self.destroying:
            return False
        self.cancel_hide_timer()
        self.cancel_reveal_timer()
        if self.dock["autohide"] and self.state in ("hidden", "hiding"):
            self.start_show()
        return True
