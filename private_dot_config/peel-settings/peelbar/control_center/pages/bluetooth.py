"""Bluetooth detail page and device rows for the control center."""

from __future__ import annotations

from ..gtk import Gdk, GLib, Gtk, Pango  # noqa: E402


class ControlCenterBluetoothPageMixin:
    def _bluetooth_page(self) -> Gtk.Widget:
        bt = self.state.get("bluetooth") or {}
        enabled = bool(bt.get("enabled"))
        discovering = bool(bt.get("discovering"))
        box = self._page()
        box.append(
            self._page_header(
                str(bt.get("icon") or "󰂲"),
                "Bluetooth",
                (
                    str(bt.get("connected_name") or "Connected")
                    if bt.get("connected")
                    else (
                        "Scanning..." if discovering else "On"
                    ) if enabled else "Disabled"
                ),
            )
        )
        box.append(
            self._control_row("Bluetooth", enabled, self._toggle_bluetooth)
        )
        box.append(
            self._action_row(
                "󰂰" if discovering else "󰂱",
                "Scan for devices",
                "Scanning..." if discovering else "Tap to discover",
                self._toggle_scan,
                active=discovering,
            )
        )
        box.append(
            self._action_row(
                "󰂳",
                "Bluetoothctl",
                "Open bluetoothctl in a terminal",
                self._open_bluetoothctl,
            )
        )
        if enabled:
            box.append(self._section("Paired devices"))
            devices = bt.get("devices") or []
            if devices:
                listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                for device in devices:
                    listing.append(self._bluetooth_row(device))
                box.append(self._scroll(listing, 230))
            else:
                box.append(self._empty("No paired devices"))
        else:
            box.append(self._empty("Bluetooth is turned off"))
        return box

    def _bluetooth_row(self, device: dict) -> Gtk.Widget:
        mac = str(device.get("mac") or "")
        connected = bool(device.get("connected"))
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        row.add_css_class("peel-cc-bt-item")
        if connected:
            row.add_css_class("connected")
        main = self._button(
            "peel-cc-bt-main",
            tooltip="Disconnect" if connected else "Connect",
        )
        main.set_hexpand(True)
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        inner.set_valign(Gtk.Align.CENTER)
        inner.append(
            self._label(str(device.get("icon") or "󰂱"), "peel-cc-list-icon", ellipsize=False)
        )
        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        meta.set_hexpand(True)
        meta.append(
            self._label(
                str(device.get("name") or mac),
                "peel-cc-list-name",
                xalign=0.0,
                max_chars=20,
            )
        )
        meta.append(
            self._label(mac, "peel-cc-list-meta", xalign=0.0, ellipsize=False)
        )
        inner.append(meta)
        main.set_child(inner)
        main.connect(
            "clicked",
            lambda *_args, address=mac, on=connected: self._bluetooth_power_device(
                address, on
            ),
        )
        row.append(main)
        battery = str(device.get("battery") or "")
        if battery:
            row.append(
                self._label(battery, "peel-cc-list-signal", ellipsize=False)
            )
        trusted = bool(device.get("trusted"))
        trust = self._button(
            "peel-cc-mini-button",
            *("trusted" if trusted else "",),
            tooltip="Trusted (click to untrust)" if trusted else "Untrusted (click to trust)",
        )
        trust.set_child(
            self._label("󰌾" if trusted else "󰂺", "peel-cc-mini-inner")
        )
        trust.connect(
            "clicked",
            lambda *_args, address=mac, on=trusted: self._action(
                ["bluetoothctl", "untrust" if on else "trust", address]
            ),
        )
        row.append(trust)
        remove = self._button(
            "peel-cc-mini-button",
            "remove",
            tooltip="Remove device",
        )
        remove.set_child(self._label("󰆴", "peel-cc-mini-inner"))
        remove.connect(
            "clicked",
            lambda *_args, address=mac: self._action(
                ["bluetoothctl", "remove", address]
            ),
        )
        row.append(remove)
        connect_button = self._button(
            "peel-cc-mini-button",
            "connect",
            *("connected" if connected else "",),
            tooltip="Disconnect" if connected else "Connect",
        )
        connect_button.set_child(
            self._label("󰄬" if connected else "󰌷", "peel-cc-mini-inner")
        )
        connect_button.connect(
            "clicked",
            lambda *_args, address=mac, on=connected: self._bluetooth_power_device(
                address, on
            ),
        )
        row.append(connect_button)
        return row
