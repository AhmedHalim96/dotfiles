"""Bar tab: presets, base colours, appearance and modules."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from ..common import COLOR_ROWS, EXTRA_COLOR_ROWS, MODULE_ROWS
from ..widgets import ColorRow, NumberRow


class BarPageMixin:
    def build_bar_page(self):
        return self.make_page(
            [
                self.build_presets_group(),
                self.build_colors_group(),
                self.build_extra_colors_group(),
                self.build_appearance_group(),
                self.build_modules_group(),
                self.build_monitors_group(),
            ]
        )


    def build_presets_group(self):
        group = Adw.PreferencesGroup(
            title="Presets",
            description="Selecting a preset applies it to every app.",
        )
        row = Adw.ActionRow(title="Palette", subtitle="Midnight is your current look")
        names = ["Choose a preset…"] + [preset.get("name", "Preset") for preset in self.presets]
        self.preset_dropdown = Gtk.DropDown.new_from_strings(names)
        self.preset_dropdown.set_valign(Gtk.Align.CENTER)
        self.preset_dropdown.connect("notify::selected", self.on_preset)
        row.add_suffix(self.preset_dropdown)
        group.add(row)
        return group

    def build_colors_group(self):
        group = Adw.PreferencesGroup(
            title="Base colors",
            description="Surfaces, borders and hover states are derived from these.",
        )
        for key, title, subtitle in COLOR_ROWS:
            row = ColorRow(
                key,
                title,
                subtitle,
                self.settings["colors"][key],
                lambda: self.mark_dirty("colors"),
            )
            self.color_rows[key] = row
            group.add(row)
        return group

    def build_extra_colors_group(self):
        group = Adw.PreferencesGroup(
            title="Accent colors", description="Icons and status badges."
        )
        for key, title in EXTRA_COLOR_ROWS:
            row = ColorRow(
                key,
                title,
                "",
                self.settings["colors"][key],
                lambda: self.mark_dirty("colors"),
            )
            self.color_rows[key] = row
            group.add(row)
        return group

    def build_appearance_group(self):
        group = Adw.PreferencesGroup(title="Bar appearance")
        appearance = self.settings["appearance"]

        def number(key, title, subtitle, low, high, step, digits, suffix="", section="appearance"):
            row = NumberRow(
                title,
                subtitle,
                appearance[key],
                low,
                high,
                step,
                digits,
                lambda: self.mark_dirty(section),
                suffix,
            )
            self.number_rows[key] = row
            group.add(row)

        number("height", "Height", "Window height in pixels", 16, 80, 1, 0, "px")
        number("margin", "Margin", "Space around the bar", 0, 40, 1, 0, "px")
        number("margin_bottom", "Bottom margin", "Gap below the bar", 0, 40, 1, 0, "px")
        number("padding", "Padding", "Inner padding of the bar", 0, 20, 1, 0, "px")
        number("radius_scale", "Corner radius", "Scales every corner radius", 0.2, 3.0, 0.1, 1, "×")
        number("font_scale", "Font scale", "Scales the whole type ramp", 0.5, 2.5, 0.05, 2, "×")
        number("border_width", "Border width", "Bar outline thickness", 0, 8, 1, 0, "px")

        opacity = NumberRow(
            "Opacity",
            "Bar background opacity",
            appearance["opacity"] * 100,
            0,
            100,
            5,
            0,
            lambda: self.mark_dirty("appearance"),
            "%",
        )
        opacity.scale = 0.01
        self.number_rows["opacity"] = opacity
        group.add(opacity)

        border_alpha = NumberRow(
            "Border opacity",
            "Strength of the bar outline color",
            appearance["border_alpha"] * 100,
            0,
            100,
            5,
            0,
            lambda: self.mark_dirty("appearance"),
            "%",
        )
        border_alpha.scale = 0.01
        self.number_rows["border_alpha"] = border_alpha
        group.add(border_alpha)
        return group

    def build_modules_group(self):
        group = Adw.PreferencesGroup(
            title="Modules",
            description="Toggles apply instantly, without reloading eww.",
        )
        for key, title, subtitle in MODULE_ROWS:
            row = Adw.SwitchRow(title=title, subtitle=subtitle)
            row.connect("notify::active", lambda *_: self.mark_dirty("modules"))
            self.module_rows[key] = row
            group.add(row)
        return group

    def build_monitors_group(self):
        group = Adw.PreferencesGroup(
            title="Monitors",
            description="Windows are generated per monitor. Edit settings.json to change them.",
        )
        for monitor in self.settings.get("monitors", []):
            row = Adw.ActionRow(
                title=monitor.get("name", "Monitor"),
                subtitle=f"window {monitor.get('window', '?')} · id {monitor.get('id', '?')}",
            )
            group.add(row)
        return group

    # ---- Mango groups -------------------------------------------------

    def populate_bar(self, settings: dict):
        for key, row in self.color_rows.items():
            row.set_hex(settings["colors"].get(key, "#000000"))
        for key, row in self.number_rows.items():
            row.set_value(settings["appearance"].get(key, 0))
        for key, row in self.module_rows.items():
            row.set_active(bool(settings["modules"].get(key, True)))

    def collect_bar(self, data: dict):
        data["colors"] = {key: row.get_hex() for key, row in self.color_rows.items()}
        data["appearance"] = {
            key: row.get_value() for key, row in self.number_rows.items()
        }
        data["modules"] = {
            key: row.get_active() for key, row in self.module_rows.items()
        }
