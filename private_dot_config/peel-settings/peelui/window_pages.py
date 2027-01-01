"""Settings window page containers, populate and collect helpers."""

from __future__ import annotations

import copy
import json
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

import gen_config as gen  # noqa: E402
import wallpaper as wp  # noqa: E402


class _WindowPagesMixin:
    def make_page(self, groups) -> Gtk.ScrolledWindow:
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        body.set_margin_top(18)
        body.set_margin_bottom(24)
        body.set_margin_start(18)
        body.set_margin_end(18)
        for group in groups:
            body.append(group)

        clamp = Adw.Clamp(maximum_size=760, tightening_threshold=620)
        clamp.set_child(body)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_child(clamp)
        return scrolled

    def make_tabbed_page(self, key: str, tabs) -> Gtk.Widget:
        """Create a page whose module groups live in nested sidebar subtabs.

        ``tabs`` is an iterable of ``(name, title, groups)`` tuples. The
        window builds the vertical sidebar tree from these and switches the
        returned stack; no horizontal switcher is shown in the content area.
        """
        tabs = list(tabs)
        if len(tabs) <= 1:
            groups = tabs[0][2] if tabs else []
            return self.make_page(groups)

        stack = Adw.ViewStack()
        stack.set_hexpand(True)
        stack.set_vexpand(True)
        content = {}
        for name, title, groups in tabs:
            page = self.make_page(groups)
            content[name] = page
            stack.add_titled(page, name, title)
        self._subtab_stacks[key] = stack
        self._subtab_content[key] = content
        self._subtab_specs[key] = [
            (name, title) for name, title, _groups in tabs
        ]
        return stack


    def populate(self, settings: dict):
        self.settings = settings
        self.populate_theme(settings)
        self.populate_interface(settings)
        self.populate_bar(settings)
        self.populate_notifications(settings)
        self.populate_mango(settings)
        self.populate_displays(settings)
        self.populate_droidcam(settings)
        self.populate_games(settings)
        self.populate_apps(settings)
        self.populate_system(settings)
        self.populate_launcher(settings)
        self.populate_commands(settings)
        self.populate_dock(settings)
        self.populate_wallpaper(settings)

        if getattr(self, "preset_dropdown", None):
            self.preset_dropdown.set_selected(0)
        self.dirty = {key: False for key in self.dirty}
        self.apply_button.remove_css_class("suggested-action")

    def on_preset(self, dropdown, _param):
        index = dropdown.get_selected()
        if index <= 0 or index > len(self.presets):
            return
        preset = self.presets[index - 1]
        colors = preset.get("colors", {})
        for key, row in self.color_rows.items():
            if key in colors:
                row.set_hex(colors[key])
        for key, row in self.mango_color_rows.items():
            role = wp.MANGO_FROM_PALETTE.get(key)
            if role and role in colors:
                row.set_hex(colors[role])
        self.mark_dirty("colors")
        self.mark_dirty("mango")
        dropdown.set_selected(0)
        name = preset.get("name", "preset")
        self.toast(f"Applying {name}…")
        self.on_apply(None)

    def on_reset(self):
        self.settings = gen.load_settings(self.settings_path)
        self.saved_text = json.dumps(self.settings, indent=2) + "\n"
        self.populate(self.settings)
        self.toast("Reverted to the saved settings")


    def collect(self) -> dict:
        data = copy.deepcopy(self.settings)
        self.collect_theme(data)
        self.collect_interface(data)
        self.collect_bar(data)
        self.collect_notifications(data)
        self.collect_mango(data)
        self.collect_displays(data)
        self.collect_droidcam(data)
        self.collect_apps(data)
        self.collect_system(data)
        self.collect_launcher(data)
        self.collect_commands(data)
        self.collect_dock(data)
        self.collect_wallpaper(data)
        return gen.sanitize(data)

    def toast(self, message: str):
        toast = Adw.Toast(title=message, timeout=5)
        self.toast_overlay.add_toast(toast)

    def on_apply(self, _button):
        if not self.apply_button.get_sensitive():
            return
        if not any(self.dirty.values()):
            self.toast("Nothing to apply")
            return
        data = self.collect()
        previous_text = self.saved_text
        dirty = dict(self.dirty)
        self.apply_button.set_sensitive(False)
        self.apply_button.set_label("Applying…")
        threading.Thread(
            target=self.apply_worker,
            args=(data, previous_text, dirty),
            daemon=True,
        ).start()
