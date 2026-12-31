"""The Launcher page: backend switch, placement, Peel styling and fuzzel."""

from __future__ import annotations

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk  # noqa: E402

from peellauncher import frecency  # noqa: E402
from ..widgets import NumberRow, TextRow, make_dropdown

LAUNCHER_ANCHOR_CHOICES = (
    ("Top center", "top"),
    ("Top left", "top-left"),
    ("Top right", "top-right"),
    ("Center", "center"),
    ("Center left", "left"),
    ("Center right", "right"),
    ("Bottom center", "bottom"),
    ("Bottom left", "bottom-left"),
    ("Bottom right", "bottom-right"),
)
LAUNCHER_ANCHOR_VALUES = tuple(value for _label, value in LAUNCHER_ANCHOR_CHOICES)


def _anchor_index(value: str) -> int:
    return (
        LAUNCHER_ANCHOR_VALUES.index(value)
        if value in LAUNCHER_ANCHOR_VALUES
        else 0
    )


def live_monitor_names() -> list[str]:
    """Return connected monitor connector names when a display is available."""
    names: list[str] = []
    try:
        display = Gdk.Display.get_default()
        if display is None:
            return names
        monitors = display.get_monitors()
        for index in range(monitors.get_n_items()):
            monitor = monitors.get_item(index)
            getter = getattr(monitor, "get_connector", None)
            if getter is None:
                continue
            connector = str(getter() or "").strip()
            if connector and connector not in names:
                names.append(connector)
    except Exception:  # noqa: BLE001 - optional outside a graphical session
        return []
    return names


class LauncherPageMixin:
    def build_launcher_page(self):
        self.launcher_native_group = None
        self.launcher_placement_group = None
        self.fuzzel_group = None
        return self.make_page(
            [
                self.build_launcher_backend_group(),
                self.build_launcher_group(),
                self.build_launcher_placement_group(),
                self.build_fuzzel_group(),
            ]
        )

    def build_launcher_backend_group(self):
        self.launcher_number_rows: dict[str, NumberRow] = {}
        self.launcher_text_rows: dict[str, TextRow] = {}
        self._launcher_backend_guard = False
        group = Adw.PreferencesGroup(
            title="Launcher",
            description=(
                "Choose the backend behind 'peel launch'. The switch takes "
                "effect on the next invocation, so fuzzel stays available as "
                "a fallback. Settings for the selected backend are shown "
                "below."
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

        self.launcher_settings_search_row = Adw.SwitchRow(
            title="Search Peel Settings pages",
            subtitle=(
                "Show Peel Settings pages in launcher search results and "
                "open them directly, like Windows Settings search"
            ),
        )
        self.launcher_settings_search_row.connect(
            "notify::active", lambda *_: self.mark_dirty("launcher")
        )
        group.add(self.launcher_settings_search_row)

        self.launcher_history_row = Adw.ActionRow(
            title="Launch history",
            subtitle=(
                "Keep recent and frequently launched apps at the top of the "
                "Peel launcher"
            ),
        )
        self.launcher_clear_history_button = Gtk.Button(
            label="Clear history"
        )
        self.launcher_clear_history_button.add_css_class(
            "destructive-action"
        )
        self.launcher_clear_history_button.set_valign(Gtk.Align.CENTER)
        self.launcher_clear_history_button.connect(
            "clicked", self.on_launcher_clear_history
        )
        self.launcher_history_row.add_suffix(
            self.launcher_clear_history_button
        )
        group.add(self.launcher_history_row)
        return group

    def on_launcher_clear_history(self, *_args):
        try:
            frecency.clear_history(frecency.configured_history_path())
        except OSError as exc:
            self.toast(f"Could not clear launch history: {exc}")
            return
        self.toast("Launch history cleared")

    def build_launcher_group(self):
        launcher = self.settings["launcher"]
        group = Adw.PreferencesGroup(
            title="Peel launcher",
            description=(
                "Native launcher styling and search behavior. Native styling "
                "is regenerated with the palette."
            ),
        )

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

        self.launcher_icon_position_row = Adw.ActionRow(
            title="Icon position",
            subtitle="Place result icons beside the text, or hide them",
        )
        self.launcher_icon_position_dropdown = make_dropdown(
            ["Left", "Right", "Hidden"], "Left"
        )
        self.launcher_icon_position_dropdown.connect(
            "notify::selected", lambda *_: self.mark_dirty("launcher")
        )
        self.launcher_icon_position_row.add_suffix(
            self.launcher_icon_position_dropdown
        )
        group.add(self.launcher_icon_position_row)

        for key, title, subtitle, low, high, step, suffix in (
            ("width", "Width", "Launcher panel width", 300, 1400, 10, "px"),
            ("lines", "Lines", "Visible result rows before scrolling", 1, 50, 1, ""),
            (
                "dmenu_lines",
                "dmenu lines",
                "Default visible result rows for --dmenu prompts",
                1,
                50,
                1,
                "",
            ),
            ("icon_size", "Icon size", "Application icon size", 16, 64, 1, "px"),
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

        opacity = NumberRow(
            "Background opacity",
            "Launcher panel transparency (lower is more transparent)",
            launcher.get("opacity", 0.96) * 100,
            10,
            100,
            1,
            0,
            lambda: self.mark_dirty("launcher"),
            "%",
        )
        opacity.scale = 0.01
        self.launcher_number_rows["opacity"] = opacity
        group.add(opacity)
        self.launcher_native_group = group
        return group

    def build_launcher_placement_group(self):
        self._launcher_placement_guard = False
        self._launcher_monitor_positions: dict[str, dict] = {}
        self._launcher_monitor_choices: tuple[str, ...] = ()
        self.launcher_placement_rows: dict[str, NumberRow] = {}
        launcher = self.settings["launcher"]
        group = Adw.PreferencesGroup(
            title="Placement",
            description=(
                "Position the native launcher on screen. The vertical margin "
                "is the gap from the top or bottom edge; each monitor can "
                "have its own anchor and margins."
            ),
        )

        self.launcher_anchor_row = Adw.ActionRow(
            title="Anchor",
            subtitle="Screen edge or corner for the launcher",
        )
        self.launcher_anchor_dropdown = make_dropdown(
            [label for label, _value in LAUNCHER_ANCHOR_CHOICES], "Top center"
        )
        self.launcher_anchor_dropdown.connect(
            "notify::selected", self.on_launcher_placement_changed
        )
        self.launcher_anchor_row.add_suffix(self.launcher_anchor_dropdown)
        group.add(self.launcher_anchor_row)

        for key, title, subtitle in (
            ("x_margin", "Horizontal margin", "Distance from the left or right edge"),
            ("y_margin", "Vertical margin", "Distance from the top or bottom edge"),
        ):
            row = NumberRow(
                title,
                subtitle,
                launcher.get(key, 0),
                0,
                4000,
                10,
                0,
                self.on_launcher_placement_changed,
                "px",
            )
            self.launcher_placement_rows[key] = row
            group.add(row)

        self.launcher_monitor_row = Adw.ActionRow(
            title="Monitor",
            subtitle="Choose a monitor for a per-monitor override",
        )
        self._launcher_monitor_model = Gtk.StringList.new([])
        self.launcher_monitor_dropdown = Gtk.DropDown(
            model=self._launcher_monitor_model
        )
        self.launcher_monitor_dropdown.set_valign(Gtk.Align.CENTER)
        self.launcher_monitor_dropdown.connect(
            "notify::selected", self.on_launcher_monitor_selected
        )
        self.launcher_monitor_row.add_suffix(self.launcher_monitor_dropdown)
        group.add(self.launcher_monitor_row)

        self.launcher_monitor_override_switch = Adw.SwitchRow(
            title="Use custom placement",
            subtitle="Override the default placement on this monitor",
        )
        self.launcher_monitor_override_switch.connect(
            "notify::active", self.on_launcher_monitor_override_toggled
        )
        group.add(self.launcher_monitor_override_switch)

        self.launcher_monitor_anchor_row = Adw.ActionRow(
            title="Monitor anchor",
            subtitle="Anchor for this monitor",
        )
        self.launcher_monitor_anchor_dropdown = make_dropdown(
            [label for label, _value in LAUNCHER_ANCHOR_CHOICES], "Top center"
        )
        self.launcher_monitor_anchor_dropdown.connect(
            "notify::selected", self.on_launcher_monitor_placement_changed
        )
        self.launcher_monitor_anchor_row.add_suffix(
            self.launcher_monitor_anchor_dropdown
        )
        group.add(self.launcher_monitor_anchor_row)

        for key, title, subtitle in (
            ("x_margin", "Monitor horizontal margin", "Distance from the side edge"),
            ("y_margin", "Monitor vertical margin", "Distance from the top or bottom edge"),
        ):
            row = NumberRow(
                title,
                subtitle,
                0,
                0,
                4000,
                10,
                0,
                self.on_launcher_monitor_placement_changed,
                "px",
            )
            self.launcher_placement_rows[f"monitor_{key}"] = row
            group.add(row)
        self.launcher_placement_group = group
        return group

    def _sync_launcher_backend_controls(self):
        dropdown = getattr(self, "launcher_backend_dropdown", None)
        if dropdown is None:
            return
        is_peel = dropdown.get_selected() == 0
        for attr in ("launcher_native_group", "launcher_placement_group"):
            group = getattr(self, attr, None)
            if group is not None:
                group.set_visible(is_peel)
        fuzzel_group = getattr(self, "fuzzel_group", None)
        if fuzzel_group is not None:
            fuzzel_group.set_visible(not is_peel)

    def on_launcher_backend_changed(self, dropdown, _param):
        if self._launcher_backend_guard:
            return
        if self.launcher_backend_row is not None:
            self.launcher_backend_row.set_subtitle(
                "Peel native launcher — GTK4 layer shell"
                if dropdown.get_selected() == 0
                else "fuzzel — forwards arguments unchanged"
            )
        self._sync_launcher_backend_controls()
        self.mark_dirty("launcher")

    def _global_launcher_placement(self) -> dict:
        selected = self.launcher_anchor_dropdown.get_selected()
        anchor = (
            LAUNCHER_ANCHOR_VALUES[selected]
            if 0 <= selected < len(LAUNCHER_ANCHOR_VALUES)
            else "top"
        )
        return {
            "anchor": anchor,
            "x_margin": round(self.launcher_placement_rows["x_margin"].get_value()),
            "y_margin": round(self.launcher_placement_rows["y_margin"].get_value()),
        }

    def _current_launcher_monitor(self) -> str:
        selected = self.launcher_monitor_dropdown.get_selected()
        if 0 <= selected < len(self._launcher_monitor_choices):
            return self._launcher_monitor_choices[selected]
        return ""

    def on_launcher_placement_changed(self, *_args):
        if self._launcher_placement_guard:
            return
        self._sync_launcher_monitor_controls()
        self.mark_dirty("launcher")

    def on_launcher_monitor_selected(self, *_args):
        if self._launcher_placement_guard:
            return
        self._sync_launcher_monitor_controls()

    def on_launcher_monitor_override_toggled(self, *_args):
        if self._launcher_placement_guard:
            return
        name = self._current_launcher_monitor()
        if not name:
            return
        if self.launcher_monitor_override_switch.get_active():
            self._launcher_monitor_positions[name] = self._global_launcher_placement()
        else:
            self._launcher_monitor_positions.pop(name, None)
        self._sync_launcher_monitor_controls()
        self.mark_dirty("launcher")

    def on_launcher_monitor_placement_changed(self, *_args):
        if self._launcher_placement_guard:
            return
        name = self._current_launcher_monitor()
        if not name or not self.launcher_monitor_override_switch.get_active():
            return
        selected = self.launcher_monitor_anchor_dropdown.get_selected()
        anchor = (
            LAUNCHER_ANCHOR_VALUES[selected]
            if 0 <= selected < len(LAUNCHER_ANCHOR_VALUES)
            else "top"
        )
        self._launcher_monitor_positions[name] = {
            "anchor": anchor,
            "x_margin": round(
                self.launcher_placement_rows["monitor_x_margin"].get_value()
            ),
            "y_margin": round(
                self.launcher_placement_rows["monitor_y_margin"].get_value()
            ),
        }
        self.mark_dirty("launcher")

    def _sync_launcher_monitor_controls(self):
        guard = self._launcher_placement_guard
        self._launcher_placement_guard = True
        try:
            name = self._current_launcher_monitor()
            active = bool(name) and name in self._launcher_monitor_positions
            self.launcher_monitor_override_switch.set_sensitive(bool(name))
            self.launcher_monitor_override_switch.set_active(active)
            placement = (
                self._launcher_monitor_positions.get(name)
                if active
                else self._global_launcher_placement()
            ) or self._global_launcher_placement()
            self.launcher_monitor_anchor_dropdown.set_selected(
                _anchor_index(str(placement.get("anchor") or "top"))
            )
            self.launcher_placement_rows["monitor_x_margin"].set_value(
                placement.get("x_margin", 16)
            )
            self.launcher_placement_rows["monitor_y_margin"].set_value(
                placement.get("y_margin", 180)
            )
            editable = bool(name) and active
            self.launcher_monitor_anchor_row.set_sensitive(editable)
            self.launcher_monitor_anchor_dropdown.set_sensitive(editable)
            for key in ("monitor_x_margin", "monitor_y_margin"):
                self.launcher_placement_rows[key].set_sensitive(editable)
        finally:
            self._launcher_placement_guard = guard

    def _set_launcher_monitor_choices(self, names: list[str]):
        guard = self._launcher_placement_guard
        self._launcher_placement_guard = True
        try:
            current = self._current_launcher_monitor()
            names = tuple(names)
            if names != self._launcher_monitor_choices:
                self._launcher_monitor_choices = names
                self._launcher_monitor_model = Gtk.StringList.new(list(names))
                self.launcher_monitor_dropdown.set_model(
                    self._launcher_monitor_model
                )
            if current in names:
                self.launcher_monitor_dropdown.set_selected(names.index(current))
            else:
                self.launcher_monitor_dropdown.set_selected(0 if names else Gtk.INVALID_LIST_POSITION)
            self.launcher_monitor_row.set_visible(bool(names))
            self.launcher_monitor_override_switch.set_visible(bool(names))
        finally:
            self._launcher_placement_guard = guard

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
        self.fuzzel_group = group
        return group

    def populate_launcher(self, settings: dict):
        launcher = settings.get("launcher") or {}
        if getattr(self, "launcher_backend_dropdown", None) is None:
            return
        self._launcher_backend_guard = True
        self._launcher_placement_guard = True
        try:
            backend = launcher.get("backend", "fuzzel")
            self.launcher_backend_dropdown.set_selected(
                0 if backend == "peel" else 1
            )
            self.launcher_settings_search_row.set_active(
                bool(launcher.get("settings_search", True))
            )
            if self.launcher_backend_row is not None:
                self.launcher_backend_row.set_subtitle(
                    "Peel native launcher — GTK4 layer shell"
                    if backend == "peel"
                    else "fuzzel — forwards arguments unchanged"
                )
            for key, row in self.launcher_number_rows.items():
                default = 0.96 if key == "opacity" else 0
                row.set_value(launcher.get(key, default))
            for key, row in self.launcher_text_rows.items():
                row.set_text_value(launcher.get(key, ""))
            icon_positions = ["left", "right", "hidden"]
            position = launcher.get("icon_position", "left")
            self.launcher_icon_position_dropdown.set_selected(
                icon_positions.index(position)
                if position in icon_positions
                else 0
            )

            self.launcher_anchor_dropdown.set_selected(
                _anchor_index(str(launcher.get("anchor") or "top"))
            )
            for key in ("x_margin", "y_margin"):
                self.launcher_placement_rows[key].set_value(
                    launcher.get(key, 16 if key == "x_margin" else 180)
                )

            positions = launcher.get("monitor_positions") or {}
            normalized: dict[str, dict] = {}
            if isinstance(positions, dict):
                for name, value in positions.items():
                    if not isinstance(name, str) or not name or not isinstance(value, dict):
                        continue
                    anchor = str(value.get("anchor") or "top")
                    normalized[name] = {
                        "anchor": anchor
                        if anchor in LAUNCHER_ANCHOR_VALUES
                        else str(launcher.get("anchor") or "top"),
                        "x_margin": max(
                            0, int(value.get("x_margin", launcher.get("x_margin", 16)))
                        ),
                        "y_margin": max(
                            0, int(value.get("y_margin", launcher.get("y_margin", 180)))
                        ),
                    }
            self._launcher_monitor_positions = normalized
            names: list[str] = []
            live = live_monitor_names()
            for monitor in settings.get("monitors") or []:
                if isinstance(monitor, dict):
                    name = str(monitor.get("name") or "").strip()
                    if name and name not in names:
                        names.append(name)
            for name in live:
                if name not in names:
                    names.append(name)
            for name in normalized:
                if name not in names:
                    names.append(name)
            self._set_launcher_monitor_choices(names)

            fuzzel = settings["apps"]["fuzzel"]
            for key, row in self.fuzzel_number_rows.items():
                row.set_value(fuzzel.get(key, 0))
            for key, row in self.fuzzel_text_rows.items():
                row.set_text_value(fuzzel.get(key, ""))
        finally:
            self._launcher_placement_guard = False
            self._launcher_backend_guard = False
        self._sync_launcher_backend_controls()
        self._sync_launcher_monitor_controls()

    def collect_launcher(self, data: dict):
        if getattr(self, "launcher_backend_dropdown", None) is None:
            return
        selected_anchor = self.launcher_anchor_dropdown.get_selected()
        anchor = (
            LAUNCHER_ANCHOR_VALUES[selected_anchor]
            if 0 <= selected_anchor < len(LAUNCHER_ANCHOR_VALUES)
            else "top"
        )
        data["launcher"] = {
            "backend": (
                "peel"
                if self.launcher_backend_dropdown.get_selected() == 0
                else "fuzzel"
            ),
            "settings_search": bool(
                self.launcher_settings_search_row.get_active()
            ),
            "font": self.launcher_text_rows["font"].get_text_value(),
            "icon_theme": self.launcher_text_rows[
                "icon_theme"
            ].get_text_value(),
            "width": round(self.launcher_number_rows["width"].get_value()),
            "lines": round(self.launcher_number_rows["lines"].get_value()),
            "dmenu_lines": round(
                self.launcher_number_rows["dmenu_lines"].get_value()
            ),
            "icon_size": round(self.launcher_number_rows["icon_size"].get_value()),
            "icon_position": ("left", "right", "hidden")[
                self.launcher_icon_position_dropdown.get_selected()
            ],
            "border_width": round(
                self.launcher_number_rows["border_width"].get_value()
            ),
            "border_radius": round(
                self.launcher_number_rows["border_radius"].get_value()
            ),
            "opacity": round(
                self.launcher_number_rows["opacity"].get_value(), 2
            ),
            "anchor": anchor,
            "x_margin": round(
                self.launcher_placement_rows["x_margin"].get_value()
            ),
            "y_margin": round(
                self.launcher_placement_rows["y_margin"].get_value()
            ),
            "monitor_positions": {
                name: dict(value)
                for name, value in self._launcher_monitor_positions.items()
            },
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
