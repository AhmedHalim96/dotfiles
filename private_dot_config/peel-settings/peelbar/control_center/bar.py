"""Bar indicator widget and per-state styling for the control center."""

from __future__ import annotations

from .gtk import Gtk  # noqa: E402


class ControlCenterBarMixin:
    @staticmethod
    def _bar_icon(text: str, *classes: str) -> Gtk.Label:
        label = Gtk.Label(label=text)
        for name in ("peel-cc-bar-icon", *classes):
            label.add_css_class(name)
        label.set_valign(Gtk.Align.CENTER)
        return label

    def build_bar(self, monitor_name: str) -> Gtk.Widget:
        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        root.set_valign(Gtk.Align.CENTER)
        root.set_halign(Gtk.Align.CENTER)

        bell = Gtk.Button()
        bell.add_css_class("peel-pill")
        bell.add_css_class("peel-notify-bell-button")
        bell.set_focus_on_click(False)
        bell.set_valign(Gtk.Align.CENTER)
        bell.set_halign(Gtk.Align.CENTER)
        bell.set_tooltip_text("Notifications")
        bell_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        bell_row.set_valign(Gtk.Align.CENTER)
        notif = self._bar_icon("", "notif")
        count = Gtk.Label(label="")
        count.add_css_class("peel-cc-bar-count")
        count.set_valign(Gtk.Align.CENTER)
        bell_row.append(notif)
        bell_row.append(count)
        bell.set_child(bell_row)
        bell.connect(
            "clicked",
            lambda _button, monitor=monitor_name: self._toggle_notification_drawer(
                monitor
            ),
        )
        self.app._on_click(
            bell,
            self._toggle_dnd,
            button=3,
        )
        root.append(bell)

        button = Gtk.Button()
        button.add_css_class("peel-pill")
        button.add_css_class("peel-cc-bar")
        button.set_focus_on_click(False)
        button.set_valign(Gtk.Align.CENTER)
        button.set_halign(Gtk.Align.CENTER)
        button.set_tooltip_text("Quick Settings")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        row.set_valign(Gtk.Align.CENTER)
        wifi = self._bar_icon("󰤭", "wifi")
        bt = self._bar_icon("󰂲", "bt")
        vol = self._bar_icon("󰕿", "vol")
        battery = self._bar_icon("󰂑", "battery")
        profile = self._bar_icon("󰾅", "profile")
        chevron = Gtk.Label(label="󰅂")
        chevron.add_css_class("peel-cc-bar-chevron")
        chevron.set_valign(Gtk.Align.CENTER)
        for widget in (
            wifi,
            bt,
            vol,
            battery,
            profile,
            chevron,
        ):
            row.append(widget)
        button.set_child(row)
        root.append(button)

        entry = {
            "monitor": monitor_name,
            "bell": bell,
            "button": button,
            "wifi": wifi,
            "bt": bt,
            "vol": vol,
            "battery": battery,
            "profile": profile,
            "notif": notif,
            "count": count,
        }

        button.connect(
            "clicked",
            lambda _button, monitor=monitor_name, anchor=button: self.toggle(
                monitor, anchor
            ),
        )
        self.app._on_click(
            button,
            lambda monitor=monitor_name, anchor=button: self.open(
                monitor, anchor, force=True
            ),
            button=3,
        )
        self.app._on_click(button, self._toggle_mute, button=2)
        self.app._on_scroll(button, self._volume_scroll)
        self.bar_widgets.append(entry)
        self._apply_bar_entry(entry, self.state)
        return root

    def _apply_bar_entry(self, entry: dict, state: dict) -> None:
        wifi = state.get("wifi") or {}
        bt = state.get("bluetooth") or {}
        audio = state.get("audio") or {}
        battery = state.get("battery") or {}
        profile = state.get("profile") or {}
        notifications = state.get("notifications") or {}

        wifi_label = entry.get("wifi")
        if wifi_label is not None:
            wifi_label.set_label(str(wifi.get("icon") or "󰤭"))
            self._replace_state_classes(
                wifi_label,
                {
                    "active": bool(wifi.get("connected") and wifi.get("enabled")),
                    "on": bool(wifi.get("enabled") and not wifi.get("connected")),
                    "off": not bool(wifi.get("enabled")),
                },
            )
        bt_label = entry.get("bt")
        if bt_label is not None:
            bt_label.set_label(str(bt.get("icon") or "󰂲"))
            self._replace_state_classes(
                bt_label,
                {
                    "active": bool(bt.get("connected") and bt.get("enabled")),
                    "on": bool(bt.get("enabled") and not bt.get("connected")),
                    "off": not bool(bt.get("enabled")),
                },
            )
        vol_label = entry.get("vol")
        if vol_label is not None:
            muted = bool(audio.get("is_muted"))
            vol_label.set_label(str(audio.get("icon") or "󰕿"))
            self._replace_state_classes(vol_label, {"muted": muted})
            vol_label.set_tooltip_text(
                f"{'Muted' if muted else str(audio.get('volume', 0)) + '%'}"
                f"  •  {audio.get('active_sink', 'Unknown')}"
            )
        battery_label = entry.get("battery")
        if battery_label is not None:
            battery_label.set_label(str(battery.get("icon") or "󰂑"))
            self._replace_state_classes(
                battery_label,
                {
                    state: str(battery.get("state") or "unknown") == state
                    for state in (
                        "charging",
                        "full",
                        "connected",
                        "discharging",
                        "low",
                        "critical",
                        "unknown",
                    )
                },
            )
            battery_label.set_tooltip_text(
                f"{battery.get('capacity', 0)}%  •  "
                f"{battery.get('label', 'Unknown')}  •  "
                f"{profile.get('active', 'balanced')}"
            )
        profile_label = entry.get("profile")
        if profile_label is not None:
            active_profile = str(profile.get("active") or "balanced")
            profile_label.set_label(str(profile.get("icon") or "󰾅"))
            for name in ("performance", "balanced", "power-saver"):
                profile_label.remove_css_class(name)
            profile_label.add_css_class(active_profile)
        notif_label = entry.get("notif")
        if notif_label is not None:
            dnd = bool(notifications.get("dnd"))
            count = int(notifications.get("count") or 0)
            notif_label.set_label(str(notifications.get("icon") or ""))
            self._replace_state_classes(
                notif_label,
                {"muted": dnd, "unread": (not dnd and count > 0)},
            )
            tooltip = str(notifications.get("tooltip") or "Notifications")
            notif_label.set_tooltip_text(tooltip)
            bell = entry.get("bell")
            if bell is not None:
                bell.set_tooltip_text(
                    f"{tooltip} · Click for notifications · Right-click for Do Not Disturb"
                )
                bell.remove_css_class("dnd")
                bell.remove_css_class("unread")
                if dnd:
                    bell.add_css_class("dnd")
                elif count > 0:
                    bell.add_css_class("unread")
        count_label = entry.get("count")
        if count_label is not None:
            count = int(notifications.get("count") or 0)
            count_label.set_label(str(count) if count > 0 else "")
            count_label.set_visible(count > 0)

    @staticmethod
    def _replace_state_classes(widget: Gtk.Widget, states: dict[str, bool]) -> None:
        for name, enabled in states.items():
            if enabled:
                widget.add_css_class(name)
            else:
                widget.remove_css_class(name)
