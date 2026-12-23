"""Battery and power-profile detail page for the control center."""

from __future__ import annotations

from ..gtk import Gdk, GLib, Gtk, Pango  # noqa: E402


class ControlCenterBatteryPageMixin:
    def _battery_page(self) -> Gtk.Widget:
        battery = self.state.get("battery") or {}
        profile = self.state.get("profile") or {}
        state_name = str(battery.get("state") or "unknown")
        box = self._page()
        box.append(
            self._page_header(
                str(profile.get("icon") or "󰾅"),
                "Battery",
                f"{battery.get('label', 'Unknown')}  •  {profile.get('active', 'balanced')}",
            )
        )
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        hero.add_css_class("peel-cc-battery-hero")
        hero.add_css_class(state_name)
        icon = self._label(
            str(battery.get("icon") or "󰂑"),
            "peel-cc-battery-icon",
            state_name,
            ellipsize=False,
        )
        hero.append(icon)
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        meta.set_hexpand(True)
        meta.append(
            self._label(
                f"{battery.get('capacity', 0)}%",
                "peel-cc-battery-big",
                xalign=0.0,
                ellipsize=False,
            )
        )
        meta.append(
            self._label(
                str(battery.get("label") or "Unknown"),
                "peel-cc-battery-sub",
                xalign=0.0,
            )
        )
        hero.append(meta)
        box.append(hero)

        box.append(self._section("Power profile"))
        profiles = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        profiles.set_homogeneous(True)
        profiles.add_css_class("peel-cc-power-profiles")
        active_profile = str(profile.get("active") or "balanced")
        for item in profile.get("profiles") or []:
            pid = str(item.get("id") or "")
            button = self._button("peel-cc-list-item", pid)
            if pid == active_profile:
                button.add_css_class("active")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
            row.set_valign(Gtk.Align.CENTER)
            row.set_halign(Gtk.Align.CENTER)
            row.append(
                self._label(str(item.get("icon") or ""), "peel-cc-list-icon", ellipsize=False)
            )
            row.append(
                self._label(str(item.get("name") or pid), "peel-cc-list-name")
            )
            button.set_child(row)
            button.connect(
                "clicked",
                lambda *_args, target=pid: self._action(
                    ["powerprofilesctl", "set", target]
                ),
            )
            profiles.append(button)
        box.append(profiles)
        return box
