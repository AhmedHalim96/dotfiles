"""Tools page construction: screenshot, recording, bin and desktop groups."""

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
)

from ..common import BASE_DIR  # noqa: E402
from ..widgets import NumberRow, TextRow, make_dropdown  # noqa: E402



class CommandsUIMixin:
    def build_commands_page(self):
        self.commands_text_rows: dict[str, TextRow] = {}
        self.commands_number_rows: dict[str, NumberRow] = {}
        self.commands_switch_rows: dict[str, Adw.SwitchRow] = {}
        self.commands_dropdowns: dict[str, Gtk.DropDown] = {}
        self.commands_dropdown_choices: dict[str, list[str]] = {}
        self._record_proc: subprocess.Popen | None = None
        self._record_state = "idle"
        self._record_mode = ""
        self._record_output = ""
        self._record_active_since: float | None = None
        self._record_accumulated = 0.0
        self._record_timer_id = 0
        self._record_stopping = False
        self._record_started = False
        self._record_wf_pid: int | None = None
        self._record_tail: list[str] = []
        self._record_idle_status = "Idle"
        self._commands_closing = False
        self.record_start_buttons: list[Gtk.Button] = []
        return self.make_tabbed_page(
            "commands",
            [
                (
                    "screenshot",
                    "Screenshot",
                    [self.build_screenshot_commands_group()],
                ),
                (
                    "recording",
                    "Recording",
                    [self.build_record_commands_group()],
                ),
                (
                    "tools",
                    "Tools",
                    [
                        self.build_bin_commands_group(),
                        self.build_desktop_commands_group(),
                    ],
                ),
            ]
        )

    # ---- Row helpers -------------------------------------------------

    def _command_text_row(self, section: str, key: str, title: str):
        row = TextRow(title, "", lambda: self.mark_dirty("commands"))
        self.commands_text_rows[f"{section}.{key}"] = row
        return row

    def _command_switch_row(
        self, section: str, key: str, title: str, subtitle: str = ""
    ):
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        row.connect("notify::active", lambda *_: self.mark_dirty("commands"))
        self.commands_switch_rows[f"{section}.{key}"] = row
        return row

    def _command_number_row(
        self,
        section: str,
        key: str,
        title: str,
        subtitle: str,
        value: float,
        low: float,
        high: float,
        step: float,
        digits: int,
        suffix: str = "",
    ):
        row = NumberRow(
            title,
            subtitle,
            value,
            low,
            high,
            step,
            digits,
            lambda: self.mark_dirty("commands"),
            suffix,
        )
        self.commands_number_rows[f"{section}.{key}"] = row
        return row

    def _command_dropdown_row(
        self,
        section: str,
        key: str,
        title: str,
        subtitle: str,
        choices: list[str],
    ):
        row = Adw.ActionRow(title=title, subtitle=subtitle)
        options = list(choices)
        dropdown = make_dropdown(options)
        dropdown.connect("notify::selected", lambda *_: self.mark_dirty("commands"))
        row.add_suffix(dropdown)
        path = f"{section}.{key}"
        self.commands_dropdowns[path] = dropdown
        self.commands_dropdown_choices[path] = options
        return row

    # ---- Groups ------------------------------------------------------

    def build_screenshot_commands_group(self):
        shot = self.settings["commands"]["screenshot"]
        group = Adw.PreferencesGroup(
            title="Screenshot",
            description=(
                "Used by peel screenshot. Capture modes: fullscreen, region, "
                "window, freeze, freeze-region and annotate."
            ),
        )
        group.add(
            self._command_screenshot_action_row()
        )
        group.add(
            self._command_switch_row(
                "screenshot",
                "edit",
                "Open editor after capture",
                "Send the image to the editor command",
            )
        )
        group.add(
            self._command_switch_row(
                "screenshot",
                "notify",
                "Send a notification",
                "Uses the saved file as the notification icon",
            )
        )
        group.add(
            self._command_switch_row(
                "screenshot",
                "clipboard",
                "Copy to clipboard",
                "Copies the image and file path with wl-copy",
            )
        )
        group.add(
            self._command_number_row(
                "screenshot",
                "delay",
                "Countdown delay",
                "Seconds to wait before capturing; shows a notification countdown",
                shot["delay"],
                0,
                60,
                1,
                0,
                "s",
            )
        )
        group.add(
            self._command_dropdown_row(
                "screenshot",
                "format",
                "File format",
                "jpg and webp require ImageMagick",
                SCREENSHOT_FORMATS,
            )
        )
        group.add(
            self._command_text_row("screenshot", "save_dir", "Save folder")
        )

        self.commands_templates_expander = Adw.ExpanderRow(
            title="Command templates",
            subtitle=(
                "External tools and placeholders such as {input}, {output}, "
                "{mime}, {app} and {icon}"
            ),
        )
        for key, title in (
            ("grim_cmd", "Capture command (grim)"),
            ("region_cmd", "Region selector command"),
            ("freeze_cmd", "Freeze command"),
            ("window_info_cmd", "Window info command"),
            ("editor_cmd", "Editor command"),
            ("editor_writes_output", "Editor writes {output}"),
            ("clipboard_copy_cmd", "Clipboard copy command"),
            ("clipboard_paste_once_flag", "Clipboard paste-once flag"),
            ("notify_cmd", "Notification command"),
            ("imagemagick_cmd", "ImageMagick convert command"),
        ):
            if key == "editor_writes_output":
                row = self._command_switch_row(
                    "screenshot",
                    key,
                    title,
                    "Disable for editors like GIMP that only open the file",
                )
            else:
                row = self._command_text_row("screenshot", key, title)
            self.commands_templates_expander.add_row(row)
        group.add(self.commands_templates_expander)
        return group

    def build_record_commands_group(self):
        record = self.settings["commands"]["record"]
        group = Adw.PreferencesGroup(
            title="Screen recording",
            description=(
                "Used by peel record with wf-recorder. Region selects an area "
                "with slurp; Monitor asks which output to record."
            ),
        )
        group.add(
            self._command_record_action_row()
        )
        group.add(
            self._command_record_status_row()
        )
        group.add(
            self._command_text_row(
                "record", "save_dir", "Save folder (empty = current directory)"
            )
        )
        group.add(
            self._command_dropdown_row(
                "record",
                "container",
                "Container",
                "File extension for new recordings",
                RECORD_CONTAINERS,
            )
        )
        group.add(
            self._command_dropdown_row(
                "record",
                "codec",
                "Video codec",
                "libx264 is small and compatible; libx264rgb is sharper but much larger",
                RECORD_CODECS,
            )
        )
        container_dropdown = self.commands_dropdowns.get("record.container")
        if container_dropdown is not None:
            container_dropdown.connect(
                "notify::selected",
                lambda *_: self._sync_record_codec_choice(),
            )
        codec_dropdown = self.commands_dropdowns.get("record.codec")
        if codec_dropdown is not None:
            codec_dropdown.connect(
                "notify::selected",
                lambda *_: self._sync_record_codec_choice(),
            )
        group.add(
            self._command_dropdown_row(
                "record",
                "pixel_format",
                "Pixel format",
                "auto lets the encoder choose; yuv444p keeps text sharper at a larger size",
                RECORD_PIXEL_FORMATS,
            )
        )
        group.add(
            self._command_dropdown_row(
                "record",
                "preset",
                "Encoder preset",
                "Speed versus compression",
                RECORD_PRESETS,
            )
        )
        group.add(
            self._command_number_row(
                "record",
                "crf",
                "Quality (CRF)",
                "Lower values look better and create larger files; 22-28 is usually plenty",
                record["crf"],
                0,
                51,
                1,
                0,
            )
        )
        group.add(
            self._command_number_row(
                "record",
                "fps",
                "Frame rate (FPS)",
                "0 records only when the screen updates; set e.g. 60 for constant rate",
                record.get("fps", 0),
                0,
                240,
                1,
                0,
                "fps",
            )
        )
        audio_switch = self._command_switch_row(
            "record", "audio", "Record audio", "Disable to record video only"
        )
        audio_switch.connect(
            "notify::active", self._on_commands_audio_toggled
        )
        group.add(audio_switch)
        self.commands_audio_source_row = self._command_text_row(
            "record", "audio_source", "Audio source (empty = default sink monitor)"
        )
        group.add(self.commands_audio_source_row)
        return group

    def build_bin_commands_group(self):
        group = Adw.PreferencesGroup(
            title="Scripts",
            description=(
                "Used by peel bin. New script creates and installs a script "
                "directly from a GUI form; the CLI uses the editor below."
            ),
        )
        group.add(
            self._command_bin_action_row()
        )
        group.add(
            self._command_text_row("bin", "scripts_dir", "Install folder")
        )
        group.add(
            self._command_text_row(
                "bin", "editor", "CLI editor (empty = $VISUAL/$EDITOR/nvim)"
            )
        )
        group.add(self._command_text_row("bin", "shebang", "Shebang"))
        return group

    def build_desktop_commands_group(self):
        group = Adw.PreferencesGroup(
            title="Desktop entries",
            description=(
                "Used by peel desktop. New entry creates a .desktop file "
                "directly from a GUI form; the CLI uses the editor below."
            ),
        )
        group.add(
            self._command_desktop_action_row()
        )
        group.add(
            self._command_text_row(
                "desktop", "applications_dir", "Applications folder"
            )
        )
        group.add(
            self._command_text_row(
                "desktop", "editor", "CLI editor (empty = $VISUAL/$EDITOR/nvim)"
            )
        )
        group.add(
            self._command_text_row(
                "desktop", "categories", "Categories (e.g. Utility;)"
            )
        )
        group.add(
            self._command_switch_row(
                "desktop",
                "terminal",
                "Run in terminal",
                "Sets Terminal=true in the generated .desktop template",
            )
        )
        return group

    # ---- Run actions --------------------------------------------------

    def _command_action_row(self, title: str, subtitle: str) -> Adw.ActionRow:
        return Adw.ActionRow(title=title, subtitle=subtitle)

    def _command_screenshot_action_row(self) -> Adw.ActionRow:
        row = self._command_action_row(
            "Run screenshot",
            "Runs peel screenshot in the background with the settings shown in this page",
        )
        button = Gtk.MenuButton(label="Capture")
        button.set_valign(Gtk.Align.CENTER)
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)
        for mode, label in (
            ("fullscreen", "Full screen"),
            ("region", "Select region"),
            ("window", "Focused window"),
            ("freeze", "Freeze then full screen"),
            ("freeze-region", "Freeze then select region"),
            ("annotate", "Annotate screenshot"),
        ):
            item = Gtk.Button(label=label)
            item.add_css_class("flat")
            item.connect(
                "clicked",
                lambda _button, m=mode: (
                    popover.popdown(),
                    self._run_peel_background("screenshot", m),
                ),
            )
            box.append(item)
        popover.set_child(box)
        button.set_popover(popover)
        row.add_suffix(button)
        return row

    def _command_record_action_row(self) -> Adw.ActionRow:
        row = self._command_action_row(
            "Start recording",
            "Starts wf-recorder using the settings in this page; manage it with the status controls below",
        )
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        buttons.set_valign(Gtk.Align.CENTER)
        for label, monitor in (("Region", False), ("Monitor", True)):
            button = Gtk.Button(label=label)
            button.set_valign(Gtk.Align.CENTER)
            button.connect(
                "clicked",
                lambda _button, m=monitor: self._start_gui_recording(m),
            )
            buttons.append(button)
            self.record_start_buttons.append(button)
        row.add_suffix(buttons)
        return row

    def _command_record_status_row(self) -> Adw.ActionRow:
        row = self._command_action_row("Recording status", "Idle")
        self.record_status_row = row
        self.record_status_icon = Gtk.Image.new_from_icon_name(
            "media-record-symbolic"
        )
        self.record_status_icon.set_opacity(0.45)
        row.add_prefix(self.record_status_icon)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        buttons.set_valign(Gtk.Align.CENTER)
        self.record_pause_button = Gtk.Button(label="Pause")
        self.record_pause_button.set_sensitive(False)
        self.record_pause_button.set_tooltip_text(
            "Pause or resume the active wf-recorder process"
        )
        self.record_pause_button.connect(
            "clicked", self._on_record_pause_clicked
        )
        self.record_stop_button = Gtk.Button(label="Stop")
        self.record_stop_button.set_sensitive(False)
        self.record_stop_button.set_tooltip_text(
            "Stop recording and save the output file"
        )
        self.record_stop_button.connect(
            "clicked", self._on_record_stop_clicked
        )
        buttons.append(self.record_pause_button)
        buttons.append(self.record_stop_button)
        row.add_suffix(buttons)
        return row

    def _command_bin_action_row(self) -> Adw.ActionRow:
        row = self._command_action_row(
            "Create a script",
            "Creates a script directly in the configured install folder",
        )
        button = Gtk.Button(label="New script")
        button.set_valign(Gtk.Align.CENTER)
        button.connect("clicked", lambda *_: self._open_bin_dialog())
        row.add_suffix(button)
        return row

    def _command_desktop_action_row(self) -> Adw.ActionRow:
        row = self._command_action_row(
            "Create a desktop entry",
            "Creates a .desktop file directly in the configured applications folder",
        )
        button = Gtk.Button(label="New entry")
        button.set_valign(Gtk.Align.CENTER)
        button.connect("clicked", lambda *_: self._open_desktop_dialog())
        row.add_suffix(button)
        return row

    def _preview_commands_config(self) -> Path:
        """Write the current Tools tab values for a CLI preview run."""
        path = CACHE_DIR / "commands-preview.toml"
        atomic_write(path, peel_commands_config(self.collect()))
        return path

    def _preview_command_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["PEEL_CONFIG"] = str(self._preview_commands_config())
        python_path = [str(BASE_DIR)]
        if env.get("PYTHONPATH"):
            python_path.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(python_path)
        return env

    @staticmethod
    def _peel_argv(*args: str) -> list[str]:
        return [sys.executable, "-u", "-m", "peel", *args]
