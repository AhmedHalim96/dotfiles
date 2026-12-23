"""Notifications detail page for the control center."""

from __future__ import annotations

from ..gtk import Gdk, GLib, Gtk, Pango  # noqa: E402


class ControlCenterNotificationsPageMixin:
    def _notifications_page(self) -> Gtk.Widget:
        swaync = self.state.get("swaync") or {}
        dnd = bool(swaync.get("dnd"))
        box = self._page()
        box.append(
            self._page_header(
                str(swaync.get("icon") or ""),
                "Notifications",
                str(swaync.get("tooltip") or ""),
            )
        )
        box.append(
            self._control_row("Do Not Disturb", dnd, self._toggle_dnd)
        )
        box.append(
            self._action_row(
                "󰂚",
                "Notification center",
                "Open the swaync panel",
                self._open_notification_center,
            )
        )
        box.append(
            self._action_row(
                "󰎟",
                "Clear all",
                "Dismiss every notification",
                self._clear_notifications,
            )
        )
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        card.add_css_class("peel-cc-notif-card")
        card.append(
            self._label(
                str(int(swaync.get("count") or 0)),
                "peel-cc-notif-count",
                xalign=0.5,
                ellipsize=False,
            )
        )
        card.append(
            self._label(
                "unread notifications",
                "peel-cc-notif-label",
                xalign=0.5,
                ellipsize=False,
            )
        )
        box.append(card)
        return box
