"""Session power-action page for the control center."""

from __future__ import annotations

from ..gtk import Gdk, GLib, Gtk, Pango  # noqa: E402
from ..util import spawn  # noqa: E402


class ControlCenterPowerPageMixin:
    def _power_page(self) -> Gtk.Widget:
        box = self._page()
        box.append(self._page_header("󰐥", "Power", "Session controls"))

        def action(icon: str, label: str, variant: str, command: list[str], close: bool = True) -> Gtk.Button:
            button = self._button("peel-cc-power-action", variant)
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            inner.set_valign(Gtk.Align.CENTER)
            inner.set_halign(Gtk.Align.CENTER)
            inner.append(
                self._label(icon, "peel-cc-power-icon", ellipsize=False)
            )
            inner.append(
                self._label(label, "peel-cc-power-text", ellipsize=False)
            )
            button.set_child(inner)

            def run() -> None:
                spawn(command)
                if close:
                    self.app.popups.close()

            button.connect("clicked", lambda *_args: run())
            return button

        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row1.set_homogeneous(True)
        row1.append(action("󰌾", "Lock", "lock", ["loginctl", "lock-session"]))
        row1.append(action("󰤄", "Suspend", "suspend", ["systemctl", "suspend"]))
        row1.append(action("󰑐", "Reboot", "reboot", ["systemctl", "reboot"]))
        box.append(row1)
        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row2.set_homogeneous(True)
        row2.append(action("󰐥", "Power Off", "shutdown", ["systemctl", "poweroff"]))
        row2.append(action("󰍃", "Log Out", "logout", ["mmsg", "dispatch", "quit"]))
        box.append(row2)
        return box
