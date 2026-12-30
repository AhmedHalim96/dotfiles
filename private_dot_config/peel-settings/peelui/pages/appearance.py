"""Appearance pages: palette presets, base colors, accents and GTK/Qt themes."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from ..common import COLOR_ROWS, EXTRA_COLOR_ROWS
from ..widgets import ColorRow, TextRow, installed_gtk_themes, make_dropdown


class AppearancePageMixin:
    def build_theme_page(self):
        return self.make_page(
            [
                self.build_presets_group(),
                self.build_colors_group(),
                self.build_extra_colors_group(),
            ]
        )

    def build_interface_page(self):
        return self.make_page(
            [
                self.build_gtk_group(),
                self.build_kvantum_group(),
            ]
        )

    def build_presets_group(self):
        group = Adw.PreferencesGroup(
            title="Presets",
            description="Selecting a preset applies it to every app.",
        )
        row = Adw.ActionRow(title="Palette", subtitle="Midnight is your current look")
        names = ["Choose a preset…"] + [
            preset.get("name", "Preset") for preset in self.presets
        ]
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

    def build_gtk_group(self):
        group = Adw.PreferencesGroup(
            title="GTK",
            description=(
                "Theme, icons and font for GTK apps. Applied with gsettings "
                "and settings.ini at the next app launch or login."
            ),
        )
        gtk = self.settings["apps"]["gtk"]
        self.gtk_theme_names: list[str] = []

        self.gtk_switch = Adw.SwitchRow(
            title="Apply GTK settings",
            subtitle="Update gsettings, accent-color and ~/.config/gtk-* settings.ini",
        )
        self.gtk_switch.connect("notify::active", lambda *_: self.mark_dirty("apps"))
        group.add(self.gtk_switch)

        self.gtk_generate_switch = Adw.SwitchRow(
            title="Use generated Peel theme",
            subtitle=(
                "Generate ~/.local/share/themes/Peel-Dark and "
                "~/.config/gtk-4.0/peel-gtk.css from the palette"
            ),
        )
        self.gtk_generate_switch.connect(
            "notify::active", self._on_gtk_generate_toggled
        )
        group.add(self.gtk_generate_switch)

        theme_row = Adw.ActionRow(
            title="GTK theme",
            subtitle=(
                "Peel-Dark while generation is on; otherwise from "
                "~/.local/share/themes, ~/.themes or /usr/share/themes"
            ),
        )
        self.gtk_theme_dropdown = make_dropdown(
            installed_gtk_themes(gtk["theme"]), gtk["theme"]
        )
        self.gtk_theme_dropdown.connect(
            "notify::selected", lambda *_: self.mark_dirty("apps")
        )
        theme_row.add_suffix(self.gtk_theme_dropdown)
        group.add(theme_row)

        self.gtk_icon_row = TextRow(
            "Icon theme", gtk["icon_theme"], lambda: self.mark_dirty("apps")
        )
        group.add(self.gtk_icon_row)

        self.gtk_font_row = TextRow(
            "Font", gtk["font"], lambda: self.mark_dirty("apps")
        )
        group.add(self.gtk_font_row)

        self.gtk_dark_switch = Adw.SwitchRow(
            title="Prefer dark",
            subtitle="Set the GTK colour scheme to dark",
        )
        self.gtk_dark_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.gtk_dark_switch)
        return group

    def build_kvantum_group(self):
        group = Adw.PreferencesGroup(
            title="Qt (Kvantum)",
            description=(
                "Generates a Kvantum theme from the palette and selects it in "
                "kvantum.kvconfig. Qt apps load it on next launch."
            ),
        )
        self.kvantum_switch = Adw.SwitchRow(
            title="Use generated Peel Qt theme",
            subtitle=(
                "Writes ~/.config/Kvantum/Peel/ and kvantum.kvconfig; disabling "
                "restores KvArcDark"
            ),
        )
        self.kvantum_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.kvantum_switch)
        return group

    def _on_gtk_generate_toggled(self, *_args):
        current = self.settings["apps"]["gtk"].get("theme", "Peel-Dark")
        self._sync_gtk_theme_lock(current)
        self.mark_dirty("apps")

    def _sync_gtk_theme_lock(self, current: str):
        generate = self.gtk_generate_switch.get_active()
        themes = installed_gtk_themes(current)
        self.gtk_theme_names = themes
        self.gtk_theme_dropdown.set_model(Gtk.StringList.new(themes))
        self.gtk_theme_dropdown.set_sensitive(not generate)
        selected = "Peel-Dark" if generate else current
        if selected not in themes:
            selected = themes[0]
        self.gtk_theme_dropdown.set_selected(themes.index(selected))

    # ---- Populate / Collect -----------------------------------------

    def populate_theme(self, settings: dict):
        for key, row in self.color_rows.items():
            row.set_hex(settings["colors"].get(key, "#000000"))

    def collect_theme(self, data: dict):
        data["colors"] = {
            key: row.get_hex() for key, row in self.color_rows.items()
        }

    def populate_interface(self, settings: dict):
        gtk = settings["apps"]["gtk"]
        self.gtk_switch.set_active(bool(gtk.get("enabled", True)))
        self.gtk_generate_switch.set_active(bool(gtk.get("generate", True)))
        self._sync_gtk_theme_lock(gtk.get("theme", "Peel-Dark"))
        self.gtk_icon_row.set_text_value(gtk.get("icon_theme", ""))
        self.gtk_font_row.set_text_value(gtk.get("font", ""))
        self.gtk_dark_switch.set_active(bool(gtk.get("dark", True)))
        self.kvantum_switch.set_active(
            bool((settings["apps"].get("kvantum") or {}).get("enabled", True))
        )

    def collect_interface(self, data: dict):
        gtk_generate = self.gtk_generate_switch.get_active()
        if gtk_generate:
            gtk_theme = "Peel-Dark"
        else:
            selected = self.gtk_theme_dropdown.get_selected()
            themes = self.gtk_theme_names
            gtk_theme = (
                themes[selected]
                if 0 <= selected < len(themes)
                else self.settings["apps"]["gtk"].get("theme", "Peel-Dark")
            )
        apps = dict(data.get("apps") or {})
        apps["gtk"] = {
            "enabled": self.gtk_switch.get_active(),
            "generate": gtk_generate,
            "theme": gtk_theme,
            "icon_theme": self.gtk_icon_row.get_text_value(),
            "font": self.gtk_font_row.get_text_value(),
            "dark": self.gtk_dark_switch.get_active(),
        }
        apps["kvantum"] = {"enabled": self.kvantum_switch.get_active()}
        data["apps"] = apps
