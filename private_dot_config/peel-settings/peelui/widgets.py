"""Reusable libadwaita rows for colours, numbers, text and dropdowns."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from .common import hex_to_rgba, rgba_to_hex

# ---------------------------------------------------------------------------
# Widgets
# ---------------------------------------------------------------------------


class ColorRow(Adw.ActionRow):
    def __init__(self, key: str, title: str, subtitle: str, value: str, on_change):
        super().__init__(title=title, subtitle=subtitle)
        self.key = key
        self.dialog = Gtk.ColorDialog(title=title, with_alpha=False)
        self.button = Gtk.ColorDialogButton(dialog=self.dialog)
        self.button.set_valign(Gtk.Align.CENTER)
        self.button.set_rgba(hex_to_rgba(value))
        self.add_suffix(self.button)
        self.button.connect("notify::rgba", lambda *_: on_change())

    def get_hex(self) -> str:
        return rgba_to_hex(self.button.get_rgba())

    def set_hex(self, value: str) -> None:
        self.button.set_rgba(hex_to_rgba(value))


class NumberRow(Adw.ActionRow):
    def __init__(
        self,
        title: str,
        subtitle: str,
        value: float,
        low: float,
        high: float,
        step: float,
        digits: int,
        on_change,
        suffix: str = "",
    ):
        super().__init__(title=title, subtitle=subtitle)
        self.scale = 1.0
        self.offset = 0.0
        self.spin = Gtk.SpinButton.new_with_range(low, high, step)
        self.spin.set_digits(digits)
        self.spin.set_value(value)
        self.spin.set_valign(Gtk.Align.CENTER)
        self.spin.set_numeric(True)
        if suffix:
            label = Gtk.Label(label=suffix)
            label.add_css_class("dim-label")
            label.set_margin_start(6)
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            box.append(self.spin)
            box.append(label)
            self.add_suffix(box)
        else:
            self.add_suffix(self.spin)
        self.spin.connect("value-changed", lambda *_: on_change())

    def get_value(self) -> float:
        return self.spin.get_value() * self.scale + self.offset

    def set_value(self, value: float) -> None:
        self.spin.set_value((value - self.offset) / self.scale)


class TextRow(Adw.EntryRow):
    def __init__(self, title: str, value: str, on_change):
        super().__init__(title=title)
        self.set_text(value)
        self.connect("changed", lambda *_: on_change())

    def get_text_value(self) -> str:
        return self.get_text().strip()

    def set_text_value(self, value: str) -> None:
        self.set_text(value)


def make_dropdown(values: list[str], selected: str | None = None):
    dropdown = Gtk.DropDown.new_from_strings(values)
    dropdown.set_valign(Gtk.Align.CENTER)
    if selected in values:
        dropdown.set_selected(values.index(selected))
    return dropdown


def installed_gtk_themes(current: str) -> list[str]:
    names = {current}
    for root in (
        Path.home() / ".local/share/themes",
        Path.home() / ".themes",
        Path("/usr/share/themes"),
    ):
        if not root.is_dir():
            continue
        for child in root.iterdir():
            if not child.is_dir():
                continue
            if any((child / name).exists() for name in ("gtk-3.0", "gtk-4.0", "index.theme")):
                names.add(child.name)
    return sorted(names, key=str.lower)
