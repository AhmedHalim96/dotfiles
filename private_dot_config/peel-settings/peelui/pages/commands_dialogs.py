"""Tools page dialogs, control sync, populate and collect."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from peel.modules.bin_mod import save_bin_script, script_template  # noqa: E402
from peel.modules.desk_mod import desktop_content, save_desktop_entry  # noqa: E402
from peel.modules.record_mod import focused_monitor, list_monitor_names  # noqa: E402

from peelgen.common import CACHE_DIR, atomic_write  # noqa: E402
from peelgen.generators.commands import peel_commands_config  # noqa: E402
from peelgen.schema import (  # noqa: E402
    RECORD_CODECS,
    RECORD_CONTAINERS,
    RECORD_PIXEL_FORMATS,
    RECORD_PRESETS,
    SCREENSHOT_FORMATS,
    record_codec_for_container,
)

from ..common import BASE_DIR  # noqa: E402
from ..widgets import NumberRow, TextRow, make_dropdown  # noqa: E402



class CommandsDialogsMixin:
    def _current_command_values(self, section: str) -> dict:
        data = self.collect()
        return (data.get("commands") or {}).get(section) or {}

    def _new_command_dialog(
        self,
        title: str,
        action_label: str,
        width: int = 620,
        height: int = 520,
    ):
        dialog = Adw.Dialog()
        dialog.set_title(title)
        dialog.set_content_width(width)
        dialog.set_content_height(height)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: dialog.close())
        header.pack_start(cancel)
        action = Gtk.Button(label=action_label)
        action.add_css_class("suggested-action")
        header.pack_end(action)
        toolbar.add_top_bar(header)
        dialog.set_child(toolbar)
        return dialog, toolbar, action

    @staticmethod
    def _dialog_error_label() -> Gtk.Label:
        label = Gtk.Label(xalign=0)
        label.set_wrap(True)
        label.add_css_class("error")
        label.set_visible(False)
        return label

    def _open_bin_dialog(self):
        values = self._current_command_values("bin")
        template = script_template(values)
        dialog, toolbar, create = self._new_command_dialog(
            "New script", "Create", width=620, height=560
        )
        page = Adw.PreferencesPage()

        name_group = Adw.PreferencesGroup(
            title="Script",
            description=(
                "Saved into the configured install folder and made executable."
            ),
        )
        name_row = Adw.EntryRow(title="Name")
        name_group.add(name_row)
        page.add(name_group)

        content_group = Adw.PreferencesGroup(title="Contents")
        scroller = Gtk.ScrolledWindow()
        scroller.set_min_content_height(300)
        scroller.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC
        )
        scroller.set_has_frame(True)
        text_view = Gtk.TextView()
        text_view.set_monospace(True)
        text_view.set_wrap_mode(Gtk.WrapMode.NONE)
        text_view.set_left_margin(10)
        text_view.set_right_margin(10)
        text_view.set_top_margin(8)
        text_view.set_bottom_margin(8)
        text_view.get_buffer().set_text(template)
        scroller.set_child(text_view)
        content_group.add(scroller)
        error_label = self._dialog_error_label()
        content_group.add(error_label)
        page.add(content_group)
        toolbar.set_content(page)

        def on_create(*_args):
            name = name_row.get_text().strip()
            buf = text_view.get_buffer()
            content = buf.get_text(
                buf.get_start_iter(), buf.get_end_iter(), False
            )
            if not name:
                error_label.set_label("Enter a script name.")
                error_label.set_visible(True)
                name_row.grab_focus()
                return
            if not content.strip() or content.strip() == template.strip():
                error_label.set_label(
                    "The script is empty. Add some content before creating it."
                )
                error_label.set_visible(True)
                text_view.grab_focus()
                return
            try:
                dest = save_bin_script(name, content, values)
            except OSError as exc:
                error_label.set_label(f"Could not save script: {exc}")
                error_label.set_visible(True)
                return
            dialog.close()
            self.toast(f"Script saved and made executable at {dest}")

        create.connect("clicked", on_create)
        dialog.present(self)

    def _open_desktop_dialog(self):
        values = self._current_command_values("desktop")
        dialog, toolbar, create = self._new_command_dialog(
            "New desktop entry", "Create", width=620, height=580
        )
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Application",
            description=(
                "Saved to the configured applications folder as a .desktop file."
            ),
        )
        name_row = Adw.EntryRow(title="Name")
        exec_row = Adw.EntryRow(title="Command (Exec)")
        comment_row = Adw.EntryRow(title="Comment")
        categories_row = Adw.EntryRow(title="Categories")
        categories_row.set_text(str(values.get("categories") or "Utility;"))
        keywords_row = Adw.EntryRow(title="Keywords")
        terminal_row = Adw.SwitchRow(title="Run in terminal")
        terminal_row.set_active(bool(values.get("terminal", False)))
        for row in (
            name_row,
            exec_row,
            comment_row,
            categories_row,
            keywords_row,
            terminal_row,
        ):
            group.add(row)
        error_label = self._dialog_error_label()
        error_label.set_margin_top(6)
        group.add(error_label)
        page.add(group)
        toolbar.set_content(page)

        def on_create(*_args):
            name = name_row.get_text().strip()
            if not name:
                error_label.set_label("Enter an application name.")
                error_label.set_visible(True)
                name_row.grab_focus()
                return
            cfg = dict(values)
            cfg["terminal"] = bool(terminal_row.get_active())
            cfg["categories"] = (
                categories_row.get_text().strip() or "Utility;"
            )
            content = desktop_content(
                name,
                cfg,
                exec_cmd=exec_row.get_text().strip(),
                comment=comment_row.get_text().strip(),
                keywords=keywords_row.get_text().strip(),
            )
            try:
                dest = save_desktop_entry(name, content, cfg)
            except OSError as exc:
                error_label.set_label(f"Could not save desktop entry: {exc}")
                error_label.set_visible(True)
                return
            dialog.close()
            self.toast(f"Desktop entry saved to {dest}")

        create.connect("clicked", on_create)
        dialog.set_default_widget(create)
        dialog.present(self)

    # ---- Populate / collect ------------------------------------------

    def _on_commands_audio_toggled(self, *_args):
        self._sync_commands_controls()

    def _sync_commands_controls(self):
        audio = bool(self.commands_switch_rows["record.audio"].get_active())
        self.commands_audio_source_row.set_sensitive(audio)

    def _sync_record_codec_choice(self, *_args):
        container_dropdown = self.commands_dropdowns.get("record.container")
        codec_dropdown = self.commands_dropdowns.get("record.codec")
        if container_dropdown is None or codec_dropdown is None:
            return
        container_choices = self.commands_dropdown_choices.get(
            "record.container", []
        )
        codec_choices = self.commands_dropdown_choices.get("record.codec", [])
        container_index = container_dropdown.get_selected()
        codec_index = codec_dropdown.get_selected()
        if not (0 <= container_index < len(container_choices)):
            return
        if not (0 <= codec_index < len(codec_choices)):
            return
        container = container_choices[container_index]
        codec = codec_choices[codec_index]
        compatible = record_codec_for_container(container, codec)
        if compatible != codec and compatible in codec_choices:
            target = codec_choices.index(compatible)
            if codec_dropdown.get_selected() != target:
                codec_dropdown.set_selected(target)

    def populate_commands(self, settings: dict):
        commands = settings.get("commands") or {}
        for path, row in self.commands_text_rows.items():
            section, key = path.split(".", 1)
            row.set_text_value(
                str((commands.get(section) or {}).get(key, ""))
            )
        for path, row in self.commands_number_rows.items():
            section, key = path.split(".", 1)
            row.set_value(
                float((commands.get(section) or {}).get(key, 0))
            )
        for path, row in self.commands_switch_rows.items():
            section, key = path.split(".", 1)
            row.set_active(
                bool((commands.get(section) or {}).get(key, False))
            )
        for path, dropdown in self.commands_dropdowns.items():
            section, key = path.split(".", 1)
            choices = self.commands_dropdown_choices[path]
            value = (commands.get(section) or {}).get(key)
            dropdown.set_selected(
                choices.index(value) if value in choices else 0
            )
        self._sync_record_codec_choice()
        self.commands_templates_expander.set_expanded(False)
        self._sync_commands_controls()

    def collect_commands(self, data: dict):
        commands = data.setdefault("commands", {})
        for path, row in self.commands_text_rows.items():
            section, key = path.split(".", 1)
            commands.setdefault(section, {})[key] = row.get_text_value()
        for path, row in self.commands_number_rows.items():
            section, key = path.split(".", 1)
            value = row.get_value()
            if key in ("delay", "crf", "fps"):
                value = round(value)
            else:
                value = round(value, 2)
            commands.setdefault(section, {})[key] = value
        for path, row in self.commands_switch_rows.items():
            section, key = path.split(".", 1)
            commands.setdefault(section, {})[key] = row.get_active()
        for path, dropdown in self.commands_dropdowns.items():
            section, key = path.split(".", 1)
            choices = self.commands_dropdown_choices[path]
            index = dropdown.get_selected()
            commands.setdefault(section, {})[key] = (
                choices[index] if 0 <= index < len(choices) else choices[0]
            )
        record = commands.get("record")
        if isinstance(record, dict):
            record["codec"] = record_codec_for_container(
                record.get("container"), record.get("codec")
            )
