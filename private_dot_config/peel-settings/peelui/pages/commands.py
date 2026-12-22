"""Commands tab: settings for the peel CLI command modules."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from peelgen.common import CACHE_DIR, atomic_write  # noqa: E402
from peelgen.generators.commands import peel_commands_config  # noqa: E402
from peelgen.schema import (  # noqa: E402
    NOTIFY_URGENCIES,
    RECORD_CODECS,
    RECORD_CONTAINERS,
    RECORD_PRESETS,
    SCREENSHOT_FORMATS,
)

from ..common import BASE_DIR  # noqa: E402
from ..widgets import NumberRow, TextRow, make_dropdown  # noqa: E402


class CommandsPageMixin:
    def build_commands_page(self):
        self.commands_text_rows: dict[str, TextRow] = {}
        self.commands_number_rows: dict[str, NumberRow] = {}
        self.commands_switch_rows: dict[str, Adw.SwitchRow] = {}
        self.commands_dropdowns: dict[str, Gtk.DropDown] = {}
        self.commands_dropdown_choices: dict[str, list[str]] = {}
        return self.make_page(
            [
                self.build_screenshot_commands_group(),
                self.build_notify_commands_group(),
                self.build_record_commands_group(),
                self.build_bin_commands_group(),
                self.build_desktop_commands_group(),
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

    def build_notify_commands_group(self):
        notify = self.settings["commands"]["notify"]
        group = Adw.PreferencesGroup(
            title="Notifications",
            description=(
                "Used by peel notify. Identical notifications are suppressed "
                "within the dedupe window."
            ),
        )
        group.add(
            self._command_notify_action_row()
        )
        group.add(
            self._command_number_row(
                "notify",
                "dedupe_window",
                "Duplicate suppression window",
                "Seconds to ignore identical notifications; 0 disables dedupe",
                notify["dedupe_window"],
                0.0,
                60.0,
                0.5,
                1,
                "s",
            )
        )
        group.add(
            self._command_dropdown_row(
                "notify",
                "default_urgency",
                "Default urgency",
                "Used when --urgency is not passed",
                NOTIFY_URGENCIES,
            )
        )
        group.add(
            self._command_text_row(
                "notify", "default_app_name", "Default app name (optional)"
            )
        )
        group.add(
            self._command_text_row(
                "notify", "default_icon", "Default icon (optional)"
            )
        )
        return group

    def build_record_commands_group(self):
        record = self.settings["commands"]["record"]
        group = Adw.PreferencesGroup(
            title="Screen recording",
            description=(
                "Used by peel record with wf-recorder. Quick mode selects a "
                "region with slurp immediately."
            ),
        )
        group.add(
            self._command_record_action_row()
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
                "Passed to wf-recorder with -c",
                RECORD_CODECS,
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
                "Lower values look better and create larger files",
                record["crf"],
                0,
                51,
                1,
                0,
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
                "Used by peel bin. Opens an editor with a shebang template and "
                "installs the script as executable."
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
                "bin", "editor", "Editor (empty = $VISUAL/$EDITOR/nvim)"
            )
        )
        group.add(self._command_text_row("bin", "shebang", "Shebang"))
        return group

    def build_desktop_commands_group(self):
        group = Adw.PreferencesGroup(
            title="Desktop entries",
            description=(
                "Used by peel desktop. Opens an editor with a .desktop template "
                "and saves it to your applications folder."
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
                "desktop", "editor", "Editor (empty = $VISUAL/$EDITOR/nvim)"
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
            "Runs peel screenshot with the settings shown in this tab",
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

    def _command_notify_action_row(self) -> Adw.ActionRow:
        row = self._command_action_row(
            "Send test notification",
            "Runs peel notify with the urgency, app name and icon defaults above",
        )
        button = Gtk.Button(label="Notify")
        button.set_valign(Gtk.Align.CENTER)
        button.connect(
            "clicked",
            lambda *_: self._run_peel_background(
                "notify",
                "Peel Settings",
                "Test notification from Peel Settings",
            ),
        )
        row.add_suffix(button)
        return row

    def _command_record_action_row(self) -> Adw.ActionRow:
        row = self._command_action_row(
            "Start recording",
            "Opens peel record in a terminal; press Ctrl+C there to stop and save",
        )
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        buttons.set_valign(Gtk.Align.CENTER)
        for label, args in (
            ("Region", ("record", "--quick")),
            ("Monitor", ("record", "--quick", "--monitor")),
        ):
            button = Gtk.Button(label=label)
            button.connect(
                "clicked",
                lambda _button, a=args: self._run_peel_in_terminal(*a),
            )
            buttons.append(button)
        row.add_suffix(buttons)
        return row

    def _command_bin_action_row(self) -> Adw.ActionRow:
        row = self._command_action_row(
            "Create a script",
            "Opens peel bin in a terminal with the configured shebang and editor",
        )
        button = Gtk.Button(label="New script")
        button.set_valign(Gtk.Align.CENTER)
        button.connect(
            "clicked", lambda *_: self._run_peel_in_terminal("bin")
        )
        row.add_suffix(button)
        return row

    def _command_desktop_action_row(self) -> Adw.ActionRow:
        row = self._command_action_row(
            "Create a desktop entry",
            "Opens peel desktop in a terminal with the configured categories and editor",
        )
        button = Gtk.Button(label="New entry")
        button.set_valign(Gtk.Align.CENTER)
        button.connect(
            "clicked", lambda *_: self._run_peel_in_terminal("desktop")
        )
        row.add_suffix(button)
        return row

    def _preview_commands_config(self) -> Path:
        """Write the current Commands tab values for a CLI preview run."""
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
        return [sys.executable, "-m", "peel", *args]

    def _run_peel_background(self, *args: str) -> None:
        try:
            env = self._preview_command_env()
        except Exception as exc:  # noqa: BLE001 - report in the UI
            self.toast(f"Could not prepare peel {' '.join(args)}: {exc}")
            return
        log = tempfile.TemporaryFile(mode="w+b")
        try:
            proc = subprocess.Popen(
                self._peel_argv(*args),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except Exception as exc:  # noqa: BLE001 - report in the UI
            log.close()
            self.toast(f"Could not run peel {' '.join(args)}: {exc}")
            return
        self.toast(f"Started: peel {' '.join(args)}")

        def wait_for_exit() -> None:
            code = proc.wait()
            try:
                log.seek(0)
                output = log.read().decode("utf-8", errors="replace").strip()
            except OSError:
                output = ""
            finally:
                log.close()
            GLib.idle_add(self._peel_finished, args, code, output)

        threading.Thread(target=wait_for_exit, daemon=True).start()

    def _peel_finished(self, args: tuple[str, ...], code: int, output: str) -> bool:
        label = "peel " + " ".join(args)
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        if code == 0:
            detail = lines[-1][:180] if lines else "finished"
            self.toast(f"{label}: {detail}")
        else:
            detail = lines[-1][:180] if lines else f"exit status {code}"
            self.toast(f"{label} failed: {detail}")
        return False

    @staticmethod
    def _terminal_command(title: str, shell_command: str) -> list[str] | None:
        kitty = shutil.which("kitty")
        if kitty:
            return [kitty, "--title", title, "sh", "-lc", shell_command]
        foot = shutil.which("foot")
        if foot:
            return [foot, "--title", title, "sh", "-lc", shell_command]
        alacritty = shutil.which("alacritty")
        if alacritty:
            return [alacritty, "--title", title, "-e", "sh", "-lc", shell_command]
        wezterm = shutil.which("wezterm")
        if wezterm:
            return [wezterm, "start", "--", "sh", "-lc", shell_command]
        gnome_terminal = shutil.which("gnome-terminal")
        if gnome_terminal:
            return [
                gnome_terminal,
                "--title",
                title,
                "--",
                "sh",
                "-lc",
                shell_command,
            ]
        konsole = shutil.which("konsole")
        if konsole:
            return [
                konsole,
                "-p",
                f"tabtitle={title}",
                "-e",
                "sh",
                "-lc",
                shell_command,
            ]
        xterm = shutil.which("xterm")
        if xterm:
            return [xterm, "-T", title, "-e", "sh", "-lc", shell_command]
        return None

    def _run_peel_in_terminal(self, *args: str) -> None:
        try:
            env = self._preview_command_env()
        except Exception as exc:  # noqa: BLE001 - report in the UI
            self.toast(f"Could not prepare peel {' '.join(args)}: {exc}")
            return
        exports = (
            f"export PEEL_CONFIG={shlex.quote(env['PEEL_CONFIG'])}; "
            f"export PYTHONPATH={shlex.quote(env['PYTHONPATH'])}; "
        )
        command = exports + shlex.join(self._peel_argv(*args))
        command += (
            "; status=$?; "
            "printf '\\n[Peel] exited with status %s. Press Enter to close.\\n' \"$status\"; "
            "read -r _"
        )
        title = "Peel — " + " ".join(args)
        terminal = self._terminal_command(title, command)
        if terminal is None:
            self.toast(
                "No terminal emulator found (tried kitty, foot, alacritty, "
                "wezterm, gnome-terminal, konsole, xterm)"
            )
            return
        try:
            subprocess.Popen(
                terminal,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as exc:  # noqa: BLE001 - report in the UI
            self.toast(f"Could not open terminal: {exc}")
            return
        self.toast(f"Opened terminal: peel {' '.join(args)}")

    # ---- Populate / collect ------------------------------------------

    def _on_commands_audio_toggled(self, *_args):
        self._sync_commands_controls()

    def _sync_commands_controls(self):
        audio = bool(self.commands_switch_rows["record.audio"].get_active())
        self.commands_audio_source_row.set_sensitive(audio)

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
            if key in ("delay", "crf"):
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
