"""Notifications page: backend selection and SwayNC appearance."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from ..widgets import NumberRow, make_dropdown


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

    def build_swaync_group(self):
        group = Adw.PreferencesGroup(
            title="SwayNC",
            description="Notification colours are appended to style.css; geometry is written to config.json.",
        )
        swaync = self.settings["apps"]["swaync"]

        self.swaync_switch = Adw.SwitchRow(
            title="Apply Peel theme",
            subtitle="Reloads CSS and config with swaync-client",
        )
        self.swaync_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.swaync_switch)

        self.swaync_number_rows = {}

        def number(key, title, subtitle, low, high, step, digits, suffix=""):
            row = NumberRow(
                title,
                subtitle,
                swaync[key],
                low,
                high,
                step,
                digits,
                lambda: self.mark_dirty("apps"),
                suffix,
            )
            self.swaync_number_rows[key] = row
            group.add(row)

        for key, title, values in (
            ("position_x", "Horizontal position", ("left", "right")),
            ("position_y", "Vertical position", ("top", "bottom")),
        ):
            row = Adw.ActionRow(title=title)
            dropdown = make_dropdown(list(values), swaync[key])
            dropdown.connect("notify::selected", lambda *_: self.mark_dirty("apps"))
            setattr(self, f"swaync_{key}_dropdown", dropdown)
            row.add_suffix(dropdown)
            group.add(row)

        number("width", "Panel width", "Control center width", 200, 1600, 10, 0, "px")
        number(
            "height", "Panel height", "Control center height", 200, 1600, 10, 0, "px"
        )
        number(
            "notification_width",
            "Notification width",
            "Width of popup notifications",
            200,
            1600,
            10,
            0,
            "px",
        )
        number(
            "timeout",
            "Timeout",
            "Seconds before a notification hides",
            0,
            120,
            1,
            0,
            "s",
        )
        number(
            "border_radius",
            "Corner radius",
            "Notification rounding",
            0,
            40,
            1,
            0,
            "px",
        )

        opacity = NumberRow(
            "Panel opacity",
            "Background transparency",
            swaync["opacity"] * 100,
            0,
            100,
            5,
            0,
            lambda: self.mark_dirty("apps"),
            "%",
        )
        opacity.scale = 0.01
        self.swaync_number_rows["opacity"] = opacity
        group.add(opacity)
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
        if dropdown is not None:
            self._notifications_backend_guard = True
            try:
                dropdown.set_selected(1 if backend == "swaync" else 0)
            finally:
                self._notifications_backend_guard = False

        swaync = settings["apps"]["swaync"]
        self.swaync_switch.set_active(bool(swaync.get("enabled", True)))
        self.swaync_position_x_dropdown.set_selected(
            ("left", "right").index(swaync["position_x"])
        )
        self.swaync_position_y_dropdown.set_selected(
            ("top", "bottom").index(swaync["position_y"])
        )
        for key, row in self.swaync_number_rows.items():
            row.set_value(swaync.get(key, 0))

    def collect_notifications(self, data: dict):
        dropdown = getattr(self, "notifications_backend_dropdown", None)
        if dropdown is not None:
            data["notifications"] = {
                "backend": "swaync" if dropdown.get_selected() == 1 else "gtk"
            }
        apps = dict(data.get("apps") or {})
        apps["swaync"] = {
            "enabled": self.swaync_switch.get_active(),
            "position_x": ("left", "right")[
                self.swaync_position_x_dropdown.get_selected()
            ],
            "position_y": ("top", "bottom")[
                self.swaync_position_y_dropdown.get_selected()
            ],
            "width": round(
                self.swaync_number_rows["width"].get_value()
            ),
            "height": round(
                self.swaync_number_rows["height"].get_value()
            ),
            "notification_width": round(
                self.swaync_number_rows["notification_width"].get_value()
            ),
            "timeout": round(
                self.swaync_number_rows["timeout"].get_value()
            ),
            "opacity": self.swaync_number_rows["opacity"].get_value(),
            "border_radius": round(
                self.swaync_number_rows["border_radius"].get_value()
            ),
        }
        data["apps"] = apps
