"""Wallpaper tab: preview, matugen extraction and automatic sync."""

from __future__ import annotations

import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

import gen_config as gen
import wallpaper as wp

from ..widgets import make_dropdown


class WallpaperPageMixin:
    def build_wallpaper_page(self):
        return self.make_tabbed_page(
            "wallpaper",
            [
                ("wallpaper", "Wallpaper", [self.build_wallpaper_group()]),
                (
                    "colors",
                    "Colors",
                    [self.build_wallpaper_colors_group()],
                ),
            ]
        )

    # ---- Bar groups ---------------------------------------------------

    def build_wallpaper_group(self):
        group = Adw.PreferencesGroup(
            title="Variety wallpaper",
            description="Colours can be derived from the current wallpaper with matugen.",
        )

        path_row = Adw.ActionRow(title="Current wallpaper")
        self.wallpaper_path_label = Gtk.Label(label="", xalign=0)
        self.wallpaper_path_label.add_css_class("dim-label")
        self.wallpaper_path_label.set_ellipsize(3)
        self.wallpaper_path_label.set_max_width_chars(48)
        path_row.add_suffix(self.wallpaper_path_label)
        group.add(path_row)

        self.wallpaper_picture = Gtk.Picture()
        self.wallpaper_picture.set_content_fit(Gtk.ContentFit.COVER)
        self.wallpaper_picture.set_size_request(-1, 180)
        self.wallpaper_picture.add_css_class("card")
        preview_row = Adw.ActionRow()
        preview_row.set_child(self.wallpaper_picture)
        group.add(preview_row)

        self.wallpaper_button = Gtk.Button(label="Use wallpaper colors")
        self.wallpaper_button.add_css_class("suggested-action")
        self.wallpaper_button.connect("clicked", self.on_use_wallpaper)
        button_row = Adw.ActionRow(
            title="Match the session",
            subtitle="Read the wallpaper, derive a palette and apply it everywhere",
        )
        button_row.add_suffix(self.wallpaper_button)
        group.add(button_row)

        self.wallpaper_auto_switch = Adw.SwitchRow(
            title="Update automatically",
            subtitle="A systemd path unit watches Variety and recolours on wallpaper change",
        )
        self.wallpaper_auto_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("wallpaper")
        )
        group.add(self.wallpaper_auto_switch)
        return group

    def build_wallpaper_colors_group(self):
        group = Adw.PreferencesGroup(title="Color extraction")
        wallpaper = self.settings["wallpaper"]

        scheme_row = Adw.ActionRow(title="Scheme", subtitle="matugen colour scheme type")
        self.wallpaper_scheme_dropdown = make_dropdown(gen.SCHEME_TYPES, wallpaper["scheme"])
        self.wallpaper_scheme_dropdown.connect(
            "notify::selected", lambda *_: self.mark_dirty("wallpaper")
        )
        scheme_row.add_suffix(self.wallpaper_scheme_dropdown)
        group.add(scheme_row)

        mode_row = Adw.ActionRow(title="Mode", subtitle="Dark, light or automatic")
        self.wallpaper_mode_dropdown = make_dropdown(gen.SCHEME_MODES, wallpaper["mode"])
        self.wallpaper_mode_dropdown.connect(
            "notify::selected", lambda *_: self.mark_dirty("wallpaper")
        )
        mode_row.add_suffix(self.wallpaper_mode_dropdown)
        group.add(mode_row)

        prefer_row = Adw.ActionRow(title="Source color", subtitle="How matugen picks a seed")
        self.wallpaper_prefer_dropdown = make_dropdown(
            gen.SCHEME_PREFERS, wallpaper["prefer"]
        )
        self.wallpaper_prefer_dropdown.connect(
            "notify::selected", lambda *_: self.mark_dirty("wallpaper")
        )
        prefer_row.add_suffix(self.wallpaper_prefer_dropdown)
        group.add(prefer_row)
        return group

    # ---- populate -----------------------------------------------------

    def refresh_wallpaper_preview(self):
        path = wp.read_variety_wallpaper()
        self.wallpaper_path = path
        if path is None:
            self.wallpaper_path_label.set_text("Not found")
            self.wallpaper_picture.set_paintable(None)
            return
        self.wallpaper_path_label.set_text(path.name)
        try:
            texture = Gdk.Texture.new_from_filename(str(path))
            self.wallpaper_picture.set_paintable(texture)
        except Exception:  # noqa: BLE001 - preview is best effort
            self.wallpaper_picture.set_paintable(None)

    # ---- events -------------------------------------------------------

    def on_use_wallpaper(self, _button):
        path = wp.read_variety_wallpaper()
        if path is None:
            self.toast("Variety wallpaper not found")
            return
        wallpaper = self.settings["wallpaper"]
        scheme = gen.SCHEME_TYPES[self.wallpaper_scheme_dropdown.get_selected()]
        mode = gen.SCHEME_MODES[self.wallpaper_mode_dropdown.get_selected()]
        prefer = gen.SCHEME_PREFERS[self.wallpaper_prefer_dropdown.get_selected()]
        self.wallpaper_button.set_sensitive(False)
        self.wallpaper_button.set_label("Reading wallpaper…")
        threading.Thread(
            target=self.wallpaper_worker,
            args=(path, scheme, mode, prefer),
            daemon=True,
        ).start()

    def wallpaper_worker(self, path: Path, scheme: str, mode: str, prefer: str):
        try:
            palette = wp.matugen_palette(path, scheme, mode, prefer)
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            GLib.idle_add(self.wallpaper_done, None, None, str(exc))
            return
        GLib.idle_add(self.wallpaper_done, palette, path, "")

    def wallpaper_done(self, palette, path, error):
        self.wallpaper_button.set_sensitive(True)
        self.wallpaper_button.set_label("Use wallpaper colors")
        if error or palette is None:
            self.toast(f"Wallpaper colors failed: {error}")
            return False
        for key, row in self.color_rows.items():
            if key in palette:
                row.set_hex(palette[key])
        for key, row in self.mango_color_rows.items():
            role = wp.MANGO_FROM_PALETTE.get(key)
            if role and role in palette:
                row.set_hex(palette[role])
        self.wallpaper_path = path
        self.mark_dirty("colors")
        self.mark_dirty("mango")
        self.mark_dirty("wallpaper")
        self.toast("Wallpaper palette applied")
        self.on_apply(None)
        return False

    # ---- worker -------------------------------------------------------

    def populate_wallpaper(self, settings: dict):
        wallpaper = settings["wallpaper"]
        self.wallpaper_auto_switch.set_active(
            bool(wallpaper.get("auto_sync", False))
        )
        self.wallpaper_scheme_dropdown.set_selected(
            gen.SCHEME_TYPES.index(wallpaper["scheme"])
            if wallpaper["scheme"] in gen.SCHEME_TYPES
            else 0
        )
        self.wallpaper_mode_dropdown.set_selected(
            gen.SCHEME_MODES.index(wallpaper["mode"])
            if wallpaper["mode"] in gen.SCHEME_MODES
            else 0
        )
        self.wallpaper_prefer_dropdown.set_selected(
            gen.SCHEME_PREFERS.index(wallpaper["prefer"])
            if wallpaper["prefer"] in gen.SCHEME_PREFERS
            else 0
        )
        self.refresh_wallpaper_preview()

    def collect_wallpaper(self, data: dict):
        data["wallpaper"] = {
            "auto_sync": self.wallpaper_auto_switch.get_active(),
            "scheme": gen.SCHEME_TYPES[
                self.wallpaper_scheme_dropdown.get_selected()
            ],
            "mode": gen.SCHEME_MODES[self.wallpaper_mode_dropdown.get_selected()],
            "prefer": gen.SCHEME_PREFERS[
                self.wallpaper_prefer_dropdown.get_selected()
            ],
            "last_path": str(self.wallpaper_path) if self.wallpaper_path else "",
            "last_hash": self.settings["wallpaper"].get("last_hash", ""),
        }
