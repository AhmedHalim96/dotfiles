"""The Launcher page: the active backend switch, Peel launcher styling and
fuzzel styling in one place."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from ..widgets import NumberRow, TextRow


class LauncherPageMixin:
    def build_launcher_page(self):
        return self.make_page(
            [
                self.build_launcher_group(),
                self.build_fuzzel_group(),
            ]
        )

    def build_launcher_group(self):
        self.launcher_number_rows: dict[str, NumberRow] = {}
        self.launcher_text_rows: dict[str, TextRow] = {}
        self._launcher_backend_guard = False
        launcher = self.settings["launcher"]
        group = Adw.PreferencesGroup(
            title="Peel launcher",
            description=(
                "Choose the backend behind 'peel launch'. The switch takes "
                "effect on the next invocation, so fuzzel stays available as "
                "a fallback. Native styling applies to the Peel launcher and "
                "is regenerated with the palette."
            ),
        )
        self.launcher_backend_row = Adw.ActionRow(
            title="Backend", subtitle="fuzzel"
        )
        self.launcher_backend_dropdown = Gtk.DropDown.new_from_strings(
            ["Peel (native)", "fuzzel"]
        )
        self.launcher_backend_dropdown.set_valign(Gtk.Align.CENTER)
        self.launcher_backend_dropdown.connect(
            "notify::selected", self.on_launcher_backend_changed
        )
        self.launcher_backend_row.add_suffix(self.launcher_backend_dropdown)
        group.add(self.launcher_backend_row)

        for key, title, subtitle in (
            ("font", "Font", "GTK CSS font, e.g. FiraCode Nerd Font:size=11"),
            ("icon_theme", "Icon theme", "Icon theme name for application icons"),
        ):
            row = TextRow(
                title,
                launcher.get(key, ""),
                lambda: self.mark_dirty("launcher"),
            )
            self.launcher_text_rows[key] = row
            group.add(row)

        for key, title, subtitle, low, high, step, suffix in (
            ("width", "Width", "Launcher panel width", 300, 1400, 10, "px"),
            ("lines", "Lines", "Visible result rows before scrolling", 1, 50, 1, ""),
            ("border_width", "Border width", "Launcher outline", 0, 10, 1, "px"),
            ("border_radius", "Corner radius", "Launcher rounding", 0, 40, 1, "px"),
        ):
            row = NumberRow(
                title,
                subtitle,
                launcher.get(key, 0),
                low,
                high,
                step,
                0,
                lambda: self.mark_dirty("launcher"),
                suffix,
            )
            self.launcher_number_rows[key] = row
            group.add(row)
        return group

    def on_launcher_backend_changed(self, dropdown, _param):
        if self._launcher_backend_guard:
            return
        if self.launcher_backend_row is not None:
            self.launcher_backend_row.set_subtitle(
                "Peel native launcher — GTK4 layer shell"
                if dropdown.get_selected() == 0
                else "fuzzel — forwards arguments unchanged"
            )
        self.mark_dirty("launcher")

    def build_fuzzel_group(self):
        self.fuzzel_number_rows: dict[str, NumberRow] = {}
        self.fuzzel_text_rows: dict[str, TextRow] = {}
        group = Adw.PreferencesGroup(
            title="fuzzel",
            description=(
                "Fuzzel remains available through the backend switch and as "
                "a fallback. The generated theme is included last in "
                "fuzzel.ini."
            ),
        )
        fuzzel = self.settings["apps"]["fuzzel"]

        font = TextRow(
            "Font", fuzzel["font"], lambda: self.mark_dirty("launcher")
        )
        self.fuzzel_text_rows["font"] = font
        group.add(font)

        icon = TextRow(
            "Icon theme",
            fuzzel["icon_theme"],
            lambda: self.mark_dirty("launcher"),
        )
        self.fuzzel_text_rows["icon_theme"] = icon
        group.add(icon)

        for key, title, subtitle, low, high, step in (
            ("width", "Width", "Launcher width in characters", 10, 200, 1),
            ("lines", "Lines", "Visible result rows", 1, 50, 1),
            ("border_width", "Border width", "Launcher outline", 0, 10, 1),
            ("border_radius", "Corner radius", "Launcher rounding", 0, 40, 1),
        ):
            row = NumberRow(
                title,
                subtitle,
                fuzzel[key],
                low,
                high,
                step,
                0,
                lambda: self.mark_dirty("launcher"),
                "px" if "width" in key or "radius" in key else "",
            )
            self.fuzzel_number_rows[key] = row
            group.add(row)
        return group

    def populate_launcher(self, settings: dict):
        launcher = settings.get("launcher") or {}
        if getattr(self, "launcher_backend_dropdown", None) is None:
            return
        self._launcher_backend_guard = True
        try:
            backend = launcher.get("backend", "fuzzel")
            self.launcher_backend_dropdown.set_selected(
                0 if backend == "peel" else 1
            )
            if self.launcher_backend_row is not None:
                self.launcher_backend_row.set_subtitle(
                    "Peel native launcher — GTK4 layer shell"
                    if backend == "peel"
                    else "fuzzel — forwards arguments unchanged"
                )
            for key, row in self.launcher_number_rows.items():
                row.set_value(launcher.get(key, 0))
            for key, row in self.launcher_text_rows.items():
                row.set_text_value(launcher.get(key, ""))

            fuzzel = settings["apps"]["fuzzel"]
            for key, row in self.fuzzel_number_rows.items():
                row.set_value(fuzzel.get(key, 0))
            for key, row in self.fuzzel_text_rows.items():
                row.set_text_value(fuzzel.get(key, ""))
        finally:
            self._launcher_backend_guard = False

    def collect_launcher(self, data: dict):
        if getattr(self, "launcher_backend_dropdown", None) is None:
            return
        data["launcher"] = {
            "backend": (
                "peel"
                if self.launcher_backend_dropdown.get_selected() == 0
                else "fuzzel"
            ),
            "font": self.launcher_text_rows["font"].get_text_value(),
            "icon_theme": self.launcher_text_rows[
                "icon_theme"
            ].get_text_value(),
            "width": round(self.launcher_number_rows["width"].get_value()),
            "lines": round(self.launcher_number_rows["lines"].get_value()),
            "border_width": round(
                self.launcher_number_rows["border_width"].get_value()
            ),
            "border_radius": round(
                self.launcher_number_rows["border_radius"].get_value()
            ),
        }
        apps = data.get("apps")
        if not isinstance(apps, dict):
            apps = {}
            data["apps"] = apps
        apps["fuzzel"] = {
            "font": self.fuzzel_text_rows["font"].get_text_value(),
            "icon_theme": self.fuzzel_text_rows["icon_theme"].get_text_value(),
            "width": round(self.fuzzel_number_rows["width"].get_value()),
            "lines": round(self.fuzzel_number_rows["lines"].get_value()),
            "border_width": round(
                self.fuzzel_number_rows["border_width"].get_value()
            ),
            "border_radius": round(
                self.fuzzel_number_rows["border_radius"].get_value()
            ),
        }
