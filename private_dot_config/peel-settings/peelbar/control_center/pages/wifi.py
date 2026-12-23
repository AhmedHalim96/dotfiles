"""Wi-Fi detail page for the control center."""

from __future__ import annotations

from ..gtk import Gdk, GLib, Gtk, Pango  # noqa: E402


class ControlCenterWifiPageMixin:
    def _wifi_page(self) -> Gtk.Widget:
        wifi = self.state.get("wifi") or {}
        enabled = bool(wifi.get("enabled"))
        connected = bool(wifi.get("connected"))
        box = self._page()
        box.append(
            self._page_header(
                str(wifi.get("icon") or "󰤭"),
                "Wi-Fi",
                (
                    str(wifi.get("ssid") or "Connected")
                    if connected
                    else ("On" if enabled else "Disabled")
                ),
            )
        )
        box.append(
            self._control_row("Wireless", enabled, self._toggle_wifi)
        )
        if connected:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
            card.add_css_class("peel-cc-detail-card")
            card.append(
                self._stat_row("Network", str(wifi.get("ssid") or ""))
            )
            ip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            ip_row.append(self._label("IP address", "peel-cc-k", ellipsize=False))
            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            ip_row.append(spacer)
            ip_value = self._label(
                str(wifi.get("ip") or "N/A"), "peel-cc-v", ellipsize=False
            )
            ip_row.append(ip_value)
            copy = self._button("peel-cc-copy", tooltip="Copy IP address")
            copy.set_child(self._label("󰆏"))
            copy.connect(
                "clicked",
                lambda *_args, value=str(wifi.get("ip") or ""): self._copy_text(value),
            )
            ip_row.append(copy)
            card.append(ip_row)
            card.append(
                self._stat_row(
                    "Signal",
                    f"{wifi.get('signal', 0)}%  •  {wifi.get('icon', '')}",
                )
            )
            box.append(card)
        if enabled:
            box.append(self._section("Nearby networks"))
            networks = wifi.get("networks") or []
            if networks:
                listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                for net in networks:
                    ssid = str(net.get("ssid") or "")
                    if not ssid:
                        continue
                    security = str(net.get("security") or "Open")
                    listing.append(
                        self._list_button(
                            str(net.get("icon") or "󰤯"),
                            ssid,
                            f"{'󰿆' if security == 'Open' else '󰌾'}  {net.get('signal', 0)}%",
                            lambda name=ssid: self._connect_wifi(name),
                            active=bool(net.get("active")),
                            tooltip=f"Connect to {ssid}",
                        )
                    )
                box.append(self._scroll(listing, 250))
            else:
                box.append(self._empty("No networks found"))
        else:
            box.append(self._empty("Wi-Fi is turned off"))
        return box
