"""Dock tab: visibility, reveal behaviour, magnification and dock items."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from peelgen.dock_entries import installed_desktop_entries

from ..widgets import NumberRow, make_dropdown


class DockPageMixin:
    def build_dock_page(self):
        self.dock_item_rows: list[Gtk.Widget] = []
        self.dock_items: list[dict] = [
            dict(item) for item in self.settings["dock"].get("items", [])
        ]
        self.dock_entries = {
            entry.id: entry for entry in installed_desktop_entries()
        }
        return self.make_tabbed_page(
            "dock",
            [
                (
                    "behaviour",
                    "Behaviour",
                    [self.build_dock_behaviour_group()],
                ),
                (
                    "appearance",
                    "Appearance",
                    [self.build_dock_appearance_group()],
                ),
                ("items", "Items", [self.build_dock_items_group()]),
            ]
        )

    def build_dock_behaviour_group(self):
        dock = self.settings["dock"]
        group = Adw.PreferencesGroup(
            title="Dock",
            description=(
                "A floating macOS-style dock for the bottom edge of each screen. "
                "Hover the bottom edge to reveal it; clicks pass through everywhere else."
            ),
        )

        self.dock_switch = Adw.SwitchRow(
            title="Enable Peel dock",
            subtitle="Start the peel-dock user service on Apply",
        )
        self.dock_switch.connect("notify::active", lambda *_: self.mark_dirty("dock"))
        group.add(self.dock_switch)

        self.dock_monitor_names = ["Auto", "All monitors"]
        monitor_names = [
            str(monitor.get("name"))
            for monitor in self.settings.get("monitors") or []
            if isinstance(monitor, dict) and monitor.get("name")
        ]
        configured = str(dock.get("monitor") or "auto")
        if configured not in ("auto", "all") and configured not in monitor_names:
            monitor_names.append(configured)
        for name in monitor_names:
            if name not in self.dock_monitor_names:
                self.dock_monitor_names.append(name)

        monitor_row = Adw.ActionRow(
            title="Monitor",
            subtitle=(
                "Auto follows the focused monitor; All monitors shows a dock "
                "on every connected screen"
            ),
        )
        self.dock_monitor_dropdown = make_dropdown(
            self.dock_monitor_names,
            self._dock_monitor_label(configured),
        )
        self.dock_monitor_dropdown.connect(
            "notify::selected", lambda *_: self.mark_dirty("dock")
        )
        monitor_row.add_suffix(self.dock_monitor_dropdown)
        group.add(monitor_row)

        self.dock_autohide_switch = Adw.SwitchRow(
            title="Auto-hide",
            subtitle="Keep only a thin bottom reveal strip visible while hidden",
        )
        self.dock_autohide_switch.connect(
            "notify::active", self._on_dock_autohide_toggled
        )
        group.add(self.dock_autohide_switch)

        self.dock_number_rows: dict[str, NumberRow] = {}

        def number(key, title, subtitle, value, low, high, step, digits, suffix="", scale=1.0, offset=0.0):
            row = NumberRow(
                title,
                subtitle,
                value,
                low,
                high,
                step,
                digits,
                lambda: self.mark_dirty("dock"),
                suffix,
            )
            row.scale = scale
            row.offset = offset
            self.dock_number_rows[key] = row
            group.add(row)
            return row

        number(
            "reveal_delay",
            "Hover delay",
            "Seconds the pointer must rest on the bottom edge before the dock appears",
            dock["reveal_delay"],
            0.0,
            5.0,
            0.1,
            1,
            "s",
        )
        number(
            "hide_delay",
            "Hide delay",
            "Seconds to wait after the pointer leaves",
            dock["hide_delay"],
            0.5,
            30.0,
            0.5,
            1,
            "s",
        )
        number(
            "reveal_zone",
            "Reveal strip",
            "Height of the bottom hover trigger",
            dock["reveal_zone"],
            1,
            12,
            1,
            0,
            "px",
        )
        return group

    def build_dock_appearance_group(self):
        dock = self.settings["dock"]
        group = Adw.PreferencesGroup(
            title="Appearance",
            description=(
                "Colours follow the shared palette; the dock reloads its theme "
                "when you apply colours or sync a wallpaper."
            ),
        )
        def number(key, title, subtitle, value, low, high, step, digits, suffix="", scale=1.0):
            row = NumberRow(
                title,
                subtitle,
                value,
                low,
                high,
                step,
                digits,
                lambda: self.mark_dirty("dock"),
                suffix,
            )
            row.scale = scale
            self.dock_number_rows[key] = row
            group.add(row)
            return row

        number(
            "icon_size",
            "Icon size",
            "Base icon size before magnification",
            dock["icon_size"],
            24,
            96,
            1,
            0,
            "px",
        )
        number(
            "opacity",
            "Panel opacity",
            "Background transparency of the dock panel",
            dock["opacity"] * 100,
            30,
            100,
            5,
            0,
            "%",
            scale=0.01,
        )

        self.dock_magnify_switch = Adw.SwitchRow(
            title="Magnify on hover",
            subtitle="Smoothly grow icons near the pointer and nestle their neighbours",
        )
        self.dock_magnify_switch.connect(
            "notify::active", self._on_dock_magnify_toggled
        )
        group.add(self.dock_magnify_switch)

        number(
            "magnify_scale",
            "Maximum magnification",
            "Largest scale factor for the icon under the pointer",
            dock["magnify_scale"],
            1.0,
            1.8,
            0.05,
            2,
            "×",
        )

        self.dock_dots_switch = Adw.SwitchRow(
            title="Running indicators",
            subtitle="Show a dot under applications that have open windows",
        )
        self.dock_dots_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("dock")
        )
        group.add(self.dock_dots_switch)

        self.dock_clients_switch = Adw.SwitchRow(
            title="Show open windows",
            subtitle=(
                "Show unpinned running apps as one grouped icon per "
                "application, like macOS"
            ),
        )
        self.dock_clients_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("dock")
        )
        group.add(self.dock_clients_switch)

        self.dock_previews_switch = Adw.SwitchRow(
            title="Window previews",
            subtitle=(
                "Hover an app icon to see a macOS-style strip of its open "
                "window thumbnails"
            ),
        )
        self.dock_previews_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("dock")
        )
        group.add(self.dock_previews_switch)
        return group

    def build_dock_items_group(self):
        group = Adw.PreferencesGroup(
            title="Dock items",
            description=(
                "Applications, separators and custom commands, in order. Clicking "
                "a running application focuses its most recent window."
            ),
        )

        self.dock_items_list = Gtk.ListBox()
        self.dock_items_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.dock_items_list.add_css_class("boxed-list")
        items_wrap = Adw.PreferencesRow()
        items_wrap.set_activatable(False)
        items_wrap.set_selectable(False)
        items_wrap.set_child(self.dock_items_list)
        group.add(items_wrap)

        add_row = Adw.ActionRow(
            title="Add application",
            subtitle="Choose from installed desktop entries",
        )
        labels = [
            f"{entry.name} — {entry.id}" for entry in self.dock_entries.values()
        ]
        if not labels:
            labels = ["No desktop entries found"]
        self.dock_app_dropdown = make_dropdown(labels, None)
        add_button = Gtk.Button(label="Add")
        add_button.set_valign(Gtk.Align.CENTER)
        add_button.connect("clicked", self._add_dock_app)
        add_row.add_suffix(self.dock_app_dropdown)
        add_row.add_suffix(add_button)
        group.add(add_row)

        separator_row = Adw.ActionRow(
            title="Add separator",
            subtitle="A vertical divider between groups of items",
        )
        separator_button = Gtk.Button(label="Add")
        separator_button.set_valign(Gtk.Align.CENTER)
        separator_button.connect("clicked", self._add_dock_separator)
        separator_row.add_suffix(separator_button)
        group.add(separator_row)

        self.dock_command_expander = Adw.ExpanderRow(
            title="Add custom command",
            subtitle="Name, icon and a shell command run with /bin/sh -c",
        )
        self.dock_command_name_entry = Adw.EntryRow(title="Name")
        self.dock_command_icon_entry = Adw.EntryRow(
            title="Icon (theme name or path; optional)"
        )
        self.dock_command_command_entry = Adw.EntryRow(title="Command")
        self.dock_command_command_entry.set_show_apply_button(True)
        self.dock_command_command_entry.connect("apply", self._add_dock_command)
        self.dock_command_expander.add_row(self.dock_command_name_entry)
        self.dock_command_expander.add_row(self.dock_command_icon_entry)
        self.dock_command_expander.add_row(self.dock_command_command_entry)
        group.add(self.dock_command_expander)

        command_row = Adw.ActionRow(
            title="Add command",
            subtitle="Adds the command above to the end of the dock",
        )
        self.dock_command_add_button = Gtk.Button(label="Add")
        self.dock_command_add_button.set_valign(Gtk.Align.CENTER)
        self.dock_command_add_button.connect("clicked", self._add_dock_command)
        command_row.add_suffix(self.dock_command_add_button)
        group.add(command_row)
        return group

    # ---- Item list helpers --------------------------------------------

    def _dock_item_row(self, index: int, item: dict) -> Adw.ActionRow:
        kind = item.get("type")
        if kind == "app":
            desktop_id = str(item.get("id") or "")
            entry = self.dock_entries.get(desktop_id)
            title = entry.name if entry is not None else desktop_id
            subtitle = desktop_id if entry is not None else f"{desktop_id} (not installed)"
        elif kind == "command":
            title = str(item.get("name") or "Command")
            subtitle = "Command: " + str(item.get("command") or "")
        else:
            title = "Separator"
            subtitle = "Vertical divider"

        row = Adw.ActionRow(title=title, subtitle=subtitle)
        up = Gtk.Button.new_from_icon_name("go-up-symbolic")
        up.set_tooltip_text("Move up")
        up.add_css_class("flat")
        up.set_valign(Gtk.Align.CENTER)
        up.set_sensitive(index > 0)
        up.connect("clicked", lambda *_: self._move_dock_item(index, -1))
        down = Gtk.Button.new_from_icon_name("go-down-symbolic")
        down.set_tooltip_text("Move down")
        down.add_css_class("flat")
        down.set_valign(Gtk.Align.CENTER)
        down.set_sensitive(index < len(self.dock_items) - 1)
        down.connect("clicked", lambda *_: self._move_dock_item(index, 1))
        remove = Gtk.Button.new_from_icon_name("user-trash-symbolic")
        remove.set_tooltip_text("Remove")
        remove.add_css_class("flat")
        remove.set_valign(Gtk.Align.CENTER)
        remove.connect("clicked", lambda *_: self._remove_dock_item(index))
        row.add_suffix(up)
        row.add_suffix(down)
        row.add_suffix(remove)
        return row

    def _rebuild_dock_items(self) -> None:
        for row in self.dock_item_rows:
            self.dock_items_list.remove(row)
        self.dock_item_rows = []
        for index, item in enumerate(self.dock_items):
            row = self._dock_item_row(index, item)
            self.dock_items_list.append(row)
            self.dock_item_rows.append(row)
        if not self.dock_items:
            empty = Adw.ActionRow(
                title="The dock is empty",
                subtitle="Add an application, separator or command below",
            )
            empty.set_activatable(False)
            empty.set_selectable(False)
            self.dock_items_list.append(empty)
            self.dock_item_rows.append(empty)

    def _add_dock_app(self, _button) -> None:
        index = self.dock_app_dropdown.get_selected()
        entries = list(self.dock_entries.values())
        if index == Gtk.INVALID_LIST_POSITION or not (0 <= index < len(entries)):
            self.toast("No application selected")
            return
        if len(self.dock_items) >= 64:
            self.toast("The dock supports up to 64 items")
            return
        desktop_id = entries[index].id
        if any(
            item.get("type") == "app" and item.get("id") == desktop_id
            for item in self.dock_items
        ):
            self.toast("That application is already in the dock")
            return
        self.dock_items.append({"type": "app", "id": desktop_id})
        self._rebuild_dock_items()
        self.mark_dirty("dock")

    def _add_dock_separator(self, _button) -> None:
        if len(self.dock_items) >= 64:
            self.toast("The dock supports up to 64 items")
            return
        self.dock_items.append({"type": "separator"})
        self._rebuild_dock_items()
        self.mark_dirty("dock")

    def _add_dock_command(self, *_args) -> None:
        command = self.dock_command_command_entry.get_text().strip()
        if not command or "\n" in command or "\r" in command:
            self.toast("Enter a single-line command")
            return
        if len(self.dock_items) >= 64:
            self.toast("The dock supports up to 64 items")
            return
        name = self.dock_command_name_entry.get_text().strip() or "Command"
        icon = (
            self.dock_command_icon_entry.get_text().strip()
            or "application-x-executable"
        )
        self.dock_items.append(
            {
                "type": "command",
                "name": name,
                "icon": icon,
                "command": command,
            }
        )
        self.dock_command_name_entry.set_text("")
        self.dock_command_icon_entry.set_text("")
        self.dock_command_command_entry.set_text("")
        self.dock_command_expander.set_expanded(False)
        self._rebuild_dock_items()
        self.mark_dirty("dock")

    def _move_dock_item(self, index: int, delta: int) -> None:
        target = index + delta
        if not (0 <= index < len(self.dock_items)) or not (
            0 <= target < len(self.dock_items)
        ):
            return
        self.dock_items[index], self.dock_items[target] = (
            self.dock_items[target],
            self.dock_items[index],
        )
        self._rebuild_dock_items()
        self.mark_dirty("dock")

    def _remove_dock_item(self, index: int) -> None:
        if 0 <= index < len(self.dock_items):
            del self.dock_items[index]
            self._rebuild_dock_items()
            self.mark_dirty("dock")

    def _on_dock_autohide_toggled(self, *_args) -> None:
        self._sync_dock_controls()
        self.mark_dirty("dock")

    def _on_dock_magnify_toggled(self, *_args) -> None:
        self._sync_dock_controls()
        self.mark_dirty("dock")

    def _sync_dock_controls(self) -> None:
        autohide = self.dock_autohide_switch.get_active()
        self.dock_number_rows["reveal_delay"].set_sensitive(autohide)
        self.dock_number_rows["hide_delay"].set_sensitive(autohide)
        self.dock_number_rows["reveal_zone"].set_sensitive(autohide)
        self.dock_number_rows["magnify_scale"].set_sensitive(
            self.dock_magnify_switch.get_active()
        )

    # ---- Populate / collect ------------------------------------------

    @staticmethod
    def _dock_monitor_label(monitor: str) -> str:
        if monitor == "all":
            return "All monitors"
        if monitor == "auto":
            return "Auto"
        return monitor

    def populate_dock(self, settings: dict):
        dock = settings["dock"]
        self.dock_switch.set_active(bool(dock.get("enabled", True)))
        monitor = str(dock.get("monitor") or "auto")
        if monitor not in ("auto", "all") and monitor not in self.dock_monitor_names:
            self.dock_monitor_names.append(monitor)
        label = self._dock_monitor_label(monitor)
        selected = (
            self.dock_monitor_names.index(label)
            if label in self.dock_monitor_names
            else 0
        )
        self.dock_monitor_dropdown.set_selected(selected)
        self.dock_autohide_switch.set_active(bool(dock.get("autohide", True)))
        self.dock_magnify_switch.set_active(bool(dock.get("magnify", True)))
        self.dock_dots_switch.set_active(bool(dock.get("running_dots", True)))
        self.dock_clients_switch.set_active(
            bool(dock.get("show_clients", True))
        )
        self.dock_previews_switch.set_active(
            bool(dock.get("show_previews", True))
        )
        for key, row in self.dock_number_rows.items():
            row.set_value(dock.get(key, 0))
        self.dock_items = [dict(item) for item in dock.get("items", [])]
        self._rebuild_dock_items()
        self.dock_command_name_entry.set_text("")
        self.dock_command_icon_entry.set_text("")
        self.dock_command_command_entry.set_text("")
        self._sync_dock_controls()

    def collect_dock(self, data: dict):
        selected = self.dock_monitor_dropdown.get_selected()
        monitor = (
            self.dock_monitor_names[selected]
            if 0 <= selected < len(self.dock_monitor_names)
            else "auto"
        )
        if monitor == "Auto":
            monitor = "auto"
        elif monitor == "All monitors":
            monitor = "all"
        data["dock"] = {
            "enabled": self.dock_switch.get_active(),
            "monitor": monitor,
            "icon_size": round(self.dock_number_rows["icon_size"].get_value()),
            "autohide": self.dock_autohide_switch.get_active(),
            "reveal_delay": self.dock_number_rows["reveal_delay"].get_value(),
            "hide_delay": self.dock_number_rows["hide_delay"].get_value(),
            "reveal_zone": round(self.dock_number_rows["reveal_zone"].get_value()),
            "opacity": self.dock_number_rows["opacity"].get_value(),
            "magnify": self.dock_magnify_switch.get_active(),
            "magnify_scale": self.dock_number_rows["magnify_scale"].get_value(),
            "running_dots": self.dock_dots_switch.get_active(),
            "show_clients": self.dock_clients_switch.get_active(),
            "show_previews": self.dock_previews_switch.get_active(),
            "items": [dict(item) for item in self.dock_items],
        }
