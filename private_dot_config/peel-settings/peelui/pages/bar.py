"""Bar tab: presets, base colours, appearance and per-monitor layouts."""

from __future__ import annotations

import json

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, GObject, Gtk  # noqa: E402

from peelgen.modules import (  # noqa: E402
    MODULE_KEYS,
    MODULE_SPECS,
    SLOTS,
    SLOT_TITLES,
    copy_layout,
    default_layout,
)

from ..common import COLOR_ROWS, EXTRA_COLOR_ROWS
from ..widgets import ColorRow, NumberRow


class BarPageMixin:
    def build_bar_page(self):
        return self.make_tabbed_page(
            "bar",
            [
                (
                    "general",
                    "General",
                    [
                        self.build_bar_runtime_group(),
                        self.build_presets_group(),
                    ],
                ),
                (
                    "style",
                    "Style",
                    [
                        self.build_colors_group(),
                        self.build_extra_colors_group(),
                        self.build_appearance_group(),
                    ],
                ),
                ("layout", "Layout", [self.build_bar_layout_group()]),
            ]
        )

    def build_bar_runtime_group(self):
        group = Adw.PreferencesGroup(
            title="Bar runtime",
            description=(
                "Temporary switch for trying the native GTK bar. The eww "
                "configuration stays generated and untouched, and switching "
                "back restores eww without losing settings."
            ),
        )
        row = Adw.ActionRow(
            title="Runtime",
            subtitle="eww is the stable default; GTK bar is experimental",
        )
        self.bar_runtime_dropdown = Gtk.DropDown.new_from_strings(
            ["eww (stable)", "GTK bar (experimental)"]
        )
        self.bar_runtime_dropdown.set_valign(Gtk.Align.CENTER)
        self.bar_runtime_dropdown.connect(
            "notify::selected", self.on_bar_runtime_changed
        )
        row.add_suffix(self.bar_runtime_dropdown)
        self.bar_runtime_row = row
        group.add(row)
        return group

    def on_bar_runtime_changed(self, dropdown, _param):
        if getattr(self, "_bar_runtime_guard", False):
            return
        self.mark_dirty("bar")
        runtime = "gtk" if dropdown.get_selected() == 1 else "eww"
        row = getattr(self, "bar_runtime_row", None)
        if row is not None:
            row.set_subtitle(
                "GTK bar (experimental) — Apply switches the running service"
                if runtime == "gtk"
                else "eww (stable) — the existing bar remains the default"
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

    # ---- Per-monitor bar layout editor -------------------------------

    def build_bar_layout_group(self):
        group = Adw.PreferencesGroup(
            title="Bar layout",
            description=(
                "Drag modules between Left, Centre and Right and reorder them "
                "within a column. Each monitor keeps its own layout; the system "
                "tray stays pinned at the far right."
            ),
        )
        monitors = self.settings.get("monitors") or []
        names = [str(monitor.get("name") or "Monitor") for monitor in monitors]

        self.layout_monitor_row = Adw.ActionRow(title="Monitor")
        self.layout_monitor_dropdown = Gtk.DropDown.new_from_strings(names)
        self.layout_monitor_dropdown.set_valign(Gtk.Align.CENTER)
        self.layout_monitor_dropdown.connect(
            "notify::selected", self._on_layout_monitor_changed
        )
        self.layout_monitor_row.add_suffix(self.layout_monitor_dropdown)
        group.add(self.layout_monitor_row)

        columns_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=10
        )
        columns_box.set_homogeneous(True)
        columns_box.set_hexpand(True)
        columns_box.set_margin_top(8)
        columns_box.set_margin_bottom(8)
        columns_box.set_margin_start(8)
        columns_box.set_margin_end(8)
        for slot in SLOTS:
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            column.set_hexpand(True)
            heading = Gtk.Label(label=SLOT_TITLES[slot], xalign=0)
            heading.add_css_class("heading")
            column.append(heading)

            listbox = Gtk.ListBox()
            listbox.add_css_class("boxed-list")
            listbox.add_css_class("peel-layout-list")
            listbox.set_selection_mode(Gtk.SelectionMode.NONE)
            listbox.set_hexpand(True)
            listbox.set_size_request(-1, 72)

            overlay = Gtk.Overlay()
            overlay.set_hexpand(True)
            overlay.set_child(listbox)
            empty = Gtk.Label(label="Drop modules here")
            empty.add_css_class("dim-label")
            empty.set_halign(Gtk.Align.CENTER)
            empty.set_valign(Gtk.Align.CENTER)
            empty.set_can_target(False)
            empty.set_wrap(True)
            overlay.add_overlay(empty)
            column.append(overlay)
            columns_box.append(column)

            self.layout_columns[slot] = listbox
            self.layout_empty_labels[slot] = empty
            self._attach_layout_drop_target(listbox, slot)

        columns_row = Adw.PreferencesRow()
        columns_row.set_activatable(False)
        columns_row.set_selectable(False)
        columns_row.set_child(columns_box)
        group.add(columns_row)

        actions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions_box.set_margin_top(6)
        actions_box.set_margin_bottom(6)
        actions_box.set_margin_start(8)
        actions_box.set_margin_end(8)
        self.layout_copy_button = Gtk.Button(label="Copy to all monitors")
        self.layout_copy_button.connect("clicked", self._on_copy_layout)
        self.layout_reset_button = Gtk.Button(label="Reset this monitor")
        self.layout_reset_button.connect("clicked", self._on_reset_layout)
        actions_box.append(self.layout_copy_button)
        actions_box.append(self.layout_reset_button)

        actions_row = Adw.PreferencesRow()
        actions_row.set_activatable(False)
        actions_row.set_selectable(False)
        actions_row.set_child(actions_box)
        group.add(actions_row)

        catalogue_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        catalogue_box.set_margin_top(8)
        catalogue_box.set_margin_bottom(8)
        catalogue_box.set_margin_start(8)
        catalogue_box.set_margin_end(8)
        catalogue_title = Gtk.Label(label="Add modules", xalign=0)
        catalogue_title.add_css_class("heading")
        catalogue_box.append(catalogue_title)
        catalogue_hint = Gtk.Label(
            label=(
                "Click a module to add it to its default slot, or drag it "
                "into any column."
            ),
            xalign=0,
        )
        catalogue_hint.set_wrap(True)
        catalogue_hint.add_css_class("dim-label")
        catalogue_box.append(catalogue_hint)

        self.layout_add_flow = Gtk.FlowBox()
        self.layout_add_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.layout_add_flow.set_max_children_per_line(3)
        self.layout_add_flow.set_min_children_per_line(1)
        self.layout_add_flow.set_homogeneous(False)
        self.layout_add_flow.set_column_spacing(6)
        self.layout_add_flow.set_row_spacing(6)
        self.layout_add_flow.set_hexpand(True)
        catalogue_box.append(self.layout_add_flow)
        self.layout_add_empty = Gtk.Label(
            label="All modules are already on this monitor.", xalign=0
        )
        self.layout_add_empty.add_css_class("dim-label")
        self.layout_add_empty.set_visible(False)
        catalogue_box.append(self.layout_add_empty)

        catalogue_row = Adw.PreferencesRow()
        catalogue_row.set_activatable(False)
        catalogue_row.set_selectable(False)
        catalogue_row.set_child(catalogue_box)
        group.add(catalogue_row)
        return group

    def _attach_layout_drop_target(self, widget: Gtk.Widget, slot: str):
        target = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
        target.connect(
            "enter",
            lambda _target, _x, _y, current=slot: self._layout_drop_enter(current),
        )
        target.connect(
            "motion",
            lambda _target, _x, _y, current=slot: self._layout_drop_motion(current),
        )
        target.connect(
            "leave",
            lambda _target, current=slot: self._layout_drop_leave(current),
        )
        target.connect(
            "drop",
            lambda _target, value, x, y, current=slot: self._on_layout_drop(
                current, value, x, y
            ),
        )
        widget.add_controller(target)

    def _attach_drag_source(self, widget: Gtk.Widget, payload: dict):
        content = Gdk.ContentProvider.new_for_value(
            GObject.Value(str, json.dumps(payload))
        )
        source = Gtk.DragSource.new()
        source.set_actions(Gdk.DragAction.MOVE)
        source.set_content(content)
        widget.add_controller(source)

    def _layout_drop_enter(self, slot: str):
        self._set_layout_drop_highlight(slot, True)
        return Gdk.DragAction.MOVE

    def _layout_drop_motion(self, slot: str):
        self._set_layout_drop_highlight(slot, True)
        return Gdk.DragAction.MOVE

    def _layout_drop_leave(self, slot: str):
        self._set_layout_drop_highlight(slot, False)

    def _set_layout_drop_highlight(self, slot: str, active: bool):
        listbox = self.layout_columns.get(slot)
        if listbox is None:
            return
        if active:
            listbox.add_css_class("peel-layout-drop")
        else:
            listbox.remove_css_class("peel-layout-drop")

    def _on_layout_monitor_changed(self, dropdown, _param):
        if self._layout_guard:
            return
        selected = dropdown.get_selected()
        if 0 <= selected < len(self.layouts):
            self.layout_monitor_index = selected
            self._update_layout_monitor_subtitle()
            self._render_layout_editor()

    def _update_layout_monitor_subtitle(self):
        monitors = self.settings.get("monitors") or []
        index = self.layout_monitor_index
        if 0 <= index < len(monitors):
            monitor = monitors[index]
            self.layout_monitor_row.set_subtitle(
                f"window {monitor.get('window', '?')} · id {monitor.get('id', '?')} "
                "· independent layout"
            )
        else:
            self.layout_monitor_row.set_subtitle("")

    def _load_layout_state(self, settings: dict):
        monitors = settings.get("monitors") or []
        self._layout_guard = True
        self.layouts = [
            copy_layout(
                monitor.get("layout")
                or default_layout(str(monitor.get("name") or ""))
            )
            for monitor in monitors
        ]
        names = [str(monitor.get("name") or "Monitor") for monitor in monitors]
        if 0 <= self.layout_monitor_index < len(names):
            index = self.layout_monitor_index
        else:
            index = 0
        self.layout_monitor_index = index
        self.layout_monitor_dropdown.set_model(Gtk.StringList.new(names))
        if names:
            self.layout_monitor_dropdown.set_selected(index)
        self.layout_monitor_dropdown.set_sensitive(bool(names))
        self._update_layout_monitor_subtitle()
        self._render_layout_editor()
        self._layout_guard = False

    def _schedule_layout_render(self):
        if self._layout_render_pending:
            return
        self._layout_render_pending = True
        GLib.idle_add(self._render_layout_idle)

    def _render_layout_idle(self):
        self._layout_render_pending = False
        self._render_layout_editor()
        return False

    @staticmethod
    def _clear_container(container: Gtk.Widget):
        child = container.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            container.remove(child)
            child = next_child

    def _current_layout(self) -> dict[str, list[str]] | None:
        if 0 <= self.layout_monitor_index < len(self.layouts):
            return self.layouts[self.layout_monitor_index]
        return None

    def _render_layout_editor(self):
        layout = self._current_layout()
        if layout is None:
            layout = {slot: [] for slot in SLOTS}

        for slot in SLOTS:
            listbox = self.layout_columns[slot]
            self._clear_container(listbox)
            keys = layout.get(slot, [])
            for index, key in enumerate(keys):
                spec = MODULE_SPECS.get(key)
                if spec is None:
                    continue
                row = self._make_layout_row(spec, slot, index)
                listbox.append(row)
            self.layout_empty_labels[slot].set_visible(not keys)
            listbox.remove_css_class("peel-layout-drop")

        flow = self.layout_add_flow
        self._clear_container(flow)
        present = {
            key for slot in SLOTS for key in layout.get(slot, [])
        }
        available = [
            spec for spec in MODULE_SPECS.values() if spec.key not in present
        ]
        for spec in available:
            flow.append(self._make_catalogue_button(spec))
        flow.set_visible(bool(available))
        self.layout_add_empty.set_visible(not available)
        self.layout_copy_button.set_sensitive(bool(self.layouts))
        self.layout_reset_button.set_sensitive(bool(self.layouts))

    def _make_layout_row(self, spec, slot: str, index: int) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        row.set_selectable(False)
        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        content.set_margin_top(4)
        content.set_margin_bottom(4)
        content.set_margin_start(6)
        content.set_margin_end(4)
        handle = Gtk.Label(label="⠿")
        handle.add_css_class("dim-label")
        handle.set_tooltip_text("Drag to reorder or move to another column")
        title = Gtk.Label(label=spec.title, xalign=0)
        title.set_hexpand(True)
        title.set_tooltip_text(spec.subtitle)
        remove = Gtk.Button.new_from_icon_name("window-close-symbolic")
        remove.set_tooltip_text(f"Remove {spec.title}")
        remove.add_css_class("flat")
        remove.set_valign(Gtk.Align.CENTER)
        remove.connect("clicked", lambda _button, key=spec.key: self._remove_module(key))
        content.append(handle)
        content.append(title)
        content.append(remove)
        row.set_child(content)
        self._attach_drag_source(
            row,
            {"module": spec.key, "slot": slot, "index": index},
        )
        return row

    def _make_catalogue_button(self, spec) -> Gtk.Button:
        button = Gtk.Button(label=f"＋ {spec.title}")
        button.set_tooltip_text(
            f"{spec.subtitle}. Click to add to {SLOT_TITLES[spec.default_slot]}, "
            "or drag into a column."
        )
        button.connect(
            "clicked", lambda _button, key=spec.key: self._add_module(key)
        )
        self._attach_drag_source(
            button,
            {"module": spec.key, "slot": None, "index": -1},
        )
        return button

    def _layout_drop_index(self, slot: str, y: float) -> int:
        listbox = self.layout_columns[slot]
        row = listbox.get_row_at_y(int(y))
        if row is None:
            return self._listbox_row_count(listbox)
        index = row.get_index()
        try:
            ok, bounds = row.compute_bounds(listbox)
        except Exception:  # noqa: BLE001 - geometry is only an affordance
            return index
        if not ok:
            return index
        midpoint = bounds.get_y() + bounds.get_height() / 2
        if y >= midpoint:
            index += 1
        return index

    @staticmethod
    def _listbox_row_count(listbox: Gtk.ListBox) -> int:
        count = 0
        child = listbox.get_first_child()
        while child is not None:
            if isinstance(child, Gtk.ListBoxRow):
                count += 1
            child = child.get_next_sibling()
        return count

    def _on_layout_drop(self, slot: str, value, x: float, y: float) -> bool:
        self._set_layout_drop_highlight(slot, False)
        try:
            payload = json.loads(value)
        except (TypeError, ValueError):
            return False
        if not isinstance(payload, dict):
            return False
        target_index = self._layout_drop_index(slot, y)
        return self._apply_layout_drop(slot, payload, target_index)

    def _apply_layout_drop(self, target_slot: str, payload: dict, target_index: int) -> bool:
        layout = self._current_layout()
        if layout is None or target_slot not in SLOTS:
            return False
        key = payload.get("module")
        if not isinstance(key, str) or key not in MODULE_KEYS:
            return False
        source_slot = payload.get("slot")
        source_index = payload.get("index")
        occurrences = sum(
            1 for slot in SLOTS for item in layout.get(slot, []) if item == key
        )

        if source_slot is None:
            if occurrences != 0:
                return False
            items = layout.setdefault(target_slot, [])
            target_index = max(0, min(int(target_index), len(items)))
            items.insert(target_index, key)
        elif source_slot in SLOTS and isinstance(source_index, int):
            if occurrences != 1:
                return False
            source_items = layout.get(source_slot, [])
            if not (0 <= source_index < len(source_items)):
                return False
            if source_items[source_index] != key:
                return False
            source_items.pop(source_index)
            if source_slot == target_slot and source_index < target_index:
                target_index -= 1
            target_items = layout.setdefault(target_slot, [])
            target_index = max(0, min(target_index, len(target_items)))
            target_items.insert(target_index, key)
        else:
            return False

        self.mark_dirty("monitors")
        self._schedule_layout_render()
        return True

    def _add_module(self, key: str):
        spec = MODULE_SPECS.get(key)
        layout = self._current_layout()
        if spec is None or layout is None:
            return
        if any(key in layout.get(slot, []) for slot in SLOTS):
            return
        layout.setdefault(spec.default_slot, []).append(key)
        self.mark_dirty("monitors")
        self._schedule_layout_render()

    def _remove_module(self, key: str):
        layout = self._current_layout()
        if layout is None:
            return
        for slot in SLOTS:
            items = layout.get(slot, [])
            if key in items:
                items.remove(key)
                self.mark_dirty("monitors")
                self._schedule_layout_render()
                return

    def _on_copy_layout(self, _button):
        layout = self._current_layout()
        if layout is None:
            return
        copied = copy_layout(layout)
        changed = any(existing != copied for existing in self.layouts)
        self.layouts = [copy_layout(copied) for _ in self.layouts]
        if changed:
            self.mark_dirty("monitors")
            self._schedule_layout_render()
            self.toast(f"Copied layout to all {len(self.layouts)} monitors")
        else:
            self._render_layout_editor()
            self.toast("All monitors already use this layout")

    def _on_reset_layout(self, _button):
        layout = self._current_layout()
        if layout is None:
            return
        monitors = self.settings.get("monitors") or []
        if not (0 <= self.layout_monitor_index < len(monitors)):
            return
        name = str(monitors[self.layout_monitor_index].get("name") or "")
        reset = default_layout(name)
        if layout == reset:
            self._render_layout_editor()
            self.toast(f"{name or 'Monitor'} already uses the default layout")
            return
        self.layouts[self.layout_monitor_index] = reset
        self.mark_dirty("monitors")
        self._schedule_layout_render()
        self.toast(f"Reset {name or 'monitor'} layout")

    # ---- Bar state ----------------------------------------------------

    def populate_bar(self, settings: dict):
        runtime = (settings.get("bar") or {}).get("runtime", "eww")
        dropdown = getattr(self, "bar_runtime_dropdown", None)
        if dropdown is not None:
            self._bar_runtime_guard = True
            try:
                dropdown.set_selected(1 if runtime == "gtk" else 0)
            finally:
                self._bar_runtime_guard = False
        for key, row in self.color_rows.items():
            row.set_hex(settings["colors"].get(key, "#000000"))
        for key, row in self.number_rows.items():
            row.set_value(settings["appearance"].get(key, 0))
        self._load_layout_state(settings)

    def collect_bar(self, data: dict):
        dropdown = getattr(self, "bar_runtime_dropdown", None)
        if dropdown is not None:
            data["bar"] = {
                "runtime": "gtk" if dropdown.get_selected() == 1 else "eww"
            }
        data["colors"] = {key: row.get_hex() for key, row in self.color_rows.items()}
        data["appearance"] = {
            key: row.get_value() for key, row in self.number_rows.items()
        }
        monitors = []
        for index, monitor in enumerate(data.get("monitors") or []):
            if not isinstance(monitor, dict):
                continue
            item = dict(monitor)
            if 0 <= index < len(self.layouts):
                item["layout"] = copy_layout(self.layouts[index])
            monitors.append(item)
        data["monitors"] = monitors
