"""Brightness detail page for the control center."""

from __future__ import annotations

from ..gtk import Gdk, GLib, Gtk, Pango  # noqa: E402


class ControlCenterBrightnessPageMixin:
    def _brightness_page(self) -> Gtk.Widget:
        brightness = self.state.get("brightness") or {}
        pct = max(1, min(100, int(brightness.get("pct") or 0)))
        box = self._page()
        box.append(
            self._page_header(
                str(brightness.get("icon") or "󰃠"),
                "Brightness",
                "Backlight level",
            )
        )
        slider = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        slider.add_css_class("peel-cc-slider-block")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.append(
            self._label("Screen", "peel-cc-control-label", xalign=0.0, hexpand=True)
        )
        header.append(
            self._label(
                f"{pct}%", "peel-cc-slider-value", ellipsize=False
            )
        )
        slider.append(header)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 100, 1)
        scale.add_css_class("peel-cc-scale")
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.set_value(pct)
        scale.connect(
            "change-value",
            lambda _scale, _scroll, value: self._queue_brightness(value),
        )
        slider.append(scale)
        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        foot.add_css_class("peel-cc-slider-foot")
        foot.append(self._label("1%", ellipsize=False))
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        foot.append(spacer)
        foot.append(self._label("100%", ellipsize=False))
        slider.append(foot)
        box.append(slider)

        chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        chips.set_homogeneous(True)
        chips.add_css_class("peel-cc-chip-row")
        for value in (25, 50, 75, 100):
            chip = self._button("peel-cc-chip")
            chip.set_child(self._label(f"{value}%", "peel-cc-chip-label"))
            chip.connect(
                "clicked",
                lambda *_args, v=value: self._action(
                    ["brightnessctl", "set", f"{v}%"]
                ),
            )
            chips.append(chip)
        box.append(chips)
        return box
