"""Notifications tab: backend selection and SwayNC appearance."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402


class NotificationsPageMixin:
    def build_notifications_page(self):
        return self.make_page(
            [
                self.build_notification_backend_group(),
                self.build_swaync_group(),
            ]
        )

    def build_notification_backend_group(self):
        group = Adw.PreferencesGroup(
            title="Notification backend",
            description=(
                "Choose which service owns freedesktop notifications. Peel "
                "uses peel-notify.service and renders toasts and the drawer "
                "in both the eww and GTK bars (via the standalone overlay for "
                "eww). SwayNC stops peel-notify, unmasks swaync.service and "
                "enables it with its own panel and popups. Apply switches the "
                "running service."
            ),
        )
        row = Adw.ActionRow(
            title="Backend",
            subtitle="Peel native notifications — peel-notify.service",
        )
        self.notifications_backend_dropdown = Gtk.DropDown.new_from_strings(
            ["Peel (native)", "SwayNC"]
        )
        self.notifications_backend_dropdown.set_valign(Gtk.Align.CENTER)
        self.notifications_backend_dropdown.connect(
            "notify::selected", self.on_notifications_backend_changed
        )
        row.add_suffix(self.notifications_backend_dropdown)
        self.notifications_backend_row = row
        group.add(row)
        return group

    def on_notifications_backend_changed(self, dropdown, _param):
        if getattr(self, "_notifications_backend_guard", False):
            return
        self.mark_dirty("notifications")
        row = getattr(self, "notifications_backend_row", None)
        if row is not None:
            if dropdown.get_selected() == 1:
                row.set_subtitle(
                    "SwayNC — swaync.service owns notifications and shows its own panel"
                )
            else:
                row.set_subtitle(
                    "Peel native notifications — peel-notify.service"
                )

    def populate_notifications(self, settings: dict):
        backend = (settings.get("notifications") or {}).get("backend", "gtk")
        dropdown = getattr(self, "notifications_backend_dropdown", None)
        if dropdown is None:
            return
        self._notifications_backend_guard = True
        try:
            dropdown.set_selected(1 if backend == "swaync" else 0)
        finally:
            self._notifications_backend_guard = False

    def collect_notifications(self, data: dict):
        dropdown = getattr(self, "notifications_backend_dropdown", None)
        if dropdown is None:
            return
        data["notifications"] = {
            "backend": "swaync" if dropdown.get_selected() == 1 else "gtk"
        }
