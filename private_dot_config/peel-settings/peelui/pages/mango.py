"""Mango tab: layout, window colours and effects."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from ..common import MANGO_COLOR_ROWS
from ..widgets import ColorRow, NumberRow


class MangoPageMixin:
    def build_mango_page(self):
        return self.make_tabbed_page(
            "mango",
            [
                ("layout", "Layout", [self.build_mango_layout_group()]),
                ("colors", "Colors", [self.build_mango_colors_group()]),
                ("effects", "Effects", [self.build_mango_effects_group()]),
            ]
        )


    def build_mango_layout_group(self):
        group = Adw.PreferencesGroup(
            title="Window layout",
            description="Borders, gaps and transparency. Mango reloads its config automatically.",
        )
        mango = self.settings["mango"]

        def number(key, title, subtitle, low, high, step, digits, suffix=""):
            row = NumberRow(
                title,
                subtitle,
                mango[key],
                low,
                high,
                step,
                digits,
                lambda: self.mark_dirty("mango"),
                suffix,
            )
            self.mango_number_rows[key] = row
            group.add(row)

        number("border_width", "Border width", "Focused window outline", 0, 20, 1, 0, "px")
        number("border_radius", "Corner radius", "Window corner rounding", 0, 40, 1, 0, "px")
        number("gaps_inner", "Inner gaps", "Space between tiled windows", 0, 40, 1, 0, "px")
        number("gaps_outer", "Outer gaps", "Space around the layout", 0, 80, 1, 0, "px")

        focused = NumberRow(
            "Focused opacity",
            "Opacity of the focused window",
            mango["focused_opacity"] * 100,
            0,
            100,
            5,
            0,
            lambda: self.mark_dirty("mango"),
            "%",
        )
        focused.scale = 0.01
        self.mango_number_rows["focused_opacity"] = focused
        group.add(focused)

        unfocused = NumberRow(
            "Unfocused opacity",
            "Opacity of inactive windows",
            mango["unfocused_opacity"] * 100,
            0,
            100,
            5,
            0,
            lambda: self.mark_dirty("mango"),
            "%",
        )
        unfocused.scale = 0.01
        self.mango_number_rows["unfocused_opacity"] = unfocused
        group.add(unfocused)
        return group

    def build_mango_colors_group(self):
        group = Adw.PreferencesGroup(
            title="Window colors",
            description="Applied to Mango, then reloaded with mmsg.",
        )
        for key, title, subtitle in MANGO_COLOR_ROWS:
            row = ColorRow(
                key,
                title,
                subtitle,
                self.settings["mango"]["colors"][key],
                lambda: self.mark_dirty("mango"),
            )
            self.mango_color_rows[key] = row
            group.add(row)
        return group

    def build_mango_effects_group(self):
        group = Adw.PreferencesGroup(title="Effects")
        for key, title, subtitle in (
            ("blur", "Blur", "Blur transparent windows"),
            ("shadow", "Shadows", "Draw window shadows"),
        ):
            row = Adw.SwitchRow(title=title, subtitle=subtitle)
            row.connect("notify::active", lambda *_: self.mark_dirty("mango"))
            self.mango_switch_rows[key] = row
            group.add(row)
        return group

    # ---- Apps groups --------------------------------------------------

    def populate_mango(self, settings: dict):
        for key, row in self.mango_color_rows.items():
            row.set_hex(settings["mango"]["colors"].get(key, "#000000"))
        for key, row in self.mango_number_rows.items():
            row.set_value(settings["mango"].get(key, 0))
        for key, row in self.mango_switch_rows.items():
            row.set_active(bool(settings["mango"].get(key, True)))

    def collect_mango(self, data: dict):
        data["mango"] = {
            "border_width": round(
                self.mango_number_rows["border_width"].get_value()
            ),
            "border_radius": round(
                self.mango_number_rows["border_radius"].get_value()
            ),
            "gaps_inner": round(self.mango_number_rows["gaps_inner"].get_value()),
            "gaps_outer": round(self.mango_number_rows["gaps_outer"].get_value()),
            "focused_opacity": self.mango_number_rows[
                "focused_opacity"
            ].get_value(),
            "unfocused_opacity": self.mango_number_rows[
                "unfocused_opacity"
            ].get_value(),
            "blur": self.mango_switch_rows["blur"].get_active(),
            "shadow": self.mango_switch_rows["shadow"].get_active(),
            "colors": {
                key: row.get_hex() for key, row in self.mango_color_rows.items()
            },
        }
