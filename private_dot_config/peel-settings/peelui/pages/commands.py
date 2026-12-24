"""Commands tab: settings for the peel CLI command modules."""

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
    NOTIFY_URGENCIES,
    RECORD_CODECS,
    RECORD_CONTAINERS,
    RECORD_PIXEL_FORMATS,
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
                    "notifications",
                    "Notifications",
                    [self.build_notify_commands_group()],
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

    def _command_notify_action_row(self) -> Adw.ActionRow:
        row = self._command_action_row(
            "Send test notification",
            "Runs peel notify in the background with the urgency, app name and icon defaults above",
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
        return [sys.executable, "-u", "-m", "peel", *args]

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

    # ---- Recording status / controls ---------------------------------

    def _on_record_pause_clicked(self, *_button):
        proc = self._record_proc
        if proc is None or proc.poll() is not None:
            return
        if self._record_state == "recording":
            pid = self._record_wf_pid or self._find_record_child(
                proc.pid, "wf-recorder"
            )
            if pid is None:
                self.toast("wf-recorder is not ready yet")
                return
            try:
                os.kill(pid, signal.SIGSTOP)
            except OSError as exc:
                self.toast(f"Could not pause recording: {exc}")
                return
            if self._record_active_since is not None:
                self._record_accumulated += (
                    time.monotonic() - self._record_active_since
                )
                self._record_active_since = None
            self._record_wf_pid = pid
            self._record_state = "paused"
            self._refresh_record_status()
            self.toast("Recording paused")
        elif self._record_state == "paused":
            pid = self._record_wf_pid or self._find_record_child(
                proc.pid, "wf-recorder"
            )
            if pid is None:
                self.toast("Could not find the paused wf-recorder process")
                return
            try:
                os.kill(pid, signal.SIGCONT)
            except OSError as exc:
                self.toast(f"Could not resume recording: {exc}")
                return
            self._record_wf_pid = pid
            self._record_active_since = time.monotonic()
            self._record_state = "recording"
            self._refresh_record_status()
            self.toast("Recording resumed")

    def _on_record_stop_clicked(self, *_button):
        self._request_record_stop()

    def _request_record_stop(self):
        proc = self._record_proc
        if proc is None or proc.poll() is not None:
            return
        if self._record_state == "stopping":
            return
        if (
            self._record_state == "recording"
            and self._record_active_since is not None
        ):
            self._record_accumulated += (
                time.monotonic() - self._record_active_since
            )
            self._record_active_since = None
        self._record_stopping = True
        if self._record_started:
            pid = self._record_wf_pid or self._find_record_child(
                proc.pid, "wf-recorder"
            )
            if pid is not None:
                try:
                    if self._record_state == "paused":
                        os.kill(pid, signal.SIGCONT)
                    os.kill(pid, signal.SIGINT)
                except OSError:
                    pass
            else:
                try:
                    os.killpg(proc.pid, signal.SIGINT)
                except OSError:
                    pass
        else:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                pass
        self._record_state = "stopping"
        self._refresh_record_status()
        GLib.timeout_add_seconds(10, self._force_stop_record, proc)

    def _force_stop_record(self, proc: subprocess.Popen) -> bool:
        if proc is self._record_proc and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                pass
        return False

    def _shutdown_commands(self):
        self._commands_closing = True
        proc = self._record_proc
        if proc is not None and proc.poll() is None:
            if self._record_started:
                pid = self._record_wf_pid or self._find_record_child(
                    proc.pid, "wf-recorder"
                )
                if pid is not None:
                    try:
                        if self._record_state == "paused":
                            os.kill(pid, signal.SIGCONT)
                        os.kill(pid, signal.SIGINT)
                    except OSError:
                        pass
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGINT)
                    except OSError:
                        pass
            else:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    pass
        self._stop_record_timer()

    @staticmethod
    def _process_comm(pid: int) -> str:
        try:
            return Path(f"/proc/{pid}/comm").read_text().strip()
        except OSError:
            return ""

    @classmethod
    def _process_matches(cls, pid: int, name: str) -> bool:
        if cls._process_comm(pid) == name:
            return True
        try:
            raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            return False
        for part in raw.split(b"\0")[:3]:
            if part and Path(part.decode(errors="replace")).name == name:
                return True
        return False

    @classmethod
    def _find_record_child(
        cls, parent_pid: int, name: str | None = None
    ) -> int | None:
        try:
            raw = Path(
                f"/proc/{parent_pid}/task/{parent_pid}/children"
            ).read_text()
        except OSError:
            return None
        for part in raw.split():
            try:
                pid = int(part)
            except ValueError:
                continue
            if name is None or cls._process_matches(pid, name):
                return pid
        return None

    def _open_monitor_dialog(self):
        monitors = list_monitor_names()
        if not monitors:
            self.toast("No monitors detected (is wf-recorder installed?)")
            return
        focused = focused_monitor()
        dialog = Adw.Dialog()
        dialog.set_title("Choose monitor")
        dialog.set_content_width(420)
        dialog.set_content_height(420)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: dialog.close())
        header.pack_start(cancel)
        record = Gtk.Button(label="Record")
        record.add_css_class("suggested-action")
        record.set_sensitive(False)
        header.pack_end(record)
        toolbar.add_top_bar(header)
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Connected monitors",
            description="Choose which output to record.",
        )
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listbox.add_css_class("boxed-list")
        rows: dict[Adw.ActionRow, str] = {}
        for name in monitors:
            row = Adw.ActionRow(
                title=name,
                subtitle="Focused monitor" if name == focused else "",
            )
            row.set_activatable(True)
            listbox.append(row)
            rows[row] = name
        group.add(listbox)
        page.add(group)
        toolbar.set_content(page)
        dialog.set_child(toolbar)

        def start_selected(name):
            if not name:
                return
            dialog.close()
            self._start_gui_recording(True, name)

        def on_row_selected(_widget, row):
            record.set_sensitive(row in rows)

        def on_row_activated(_widget, row):
            start_selected(rows.get(row))

        listbox.connect("row-selected", on_row_selected)
        listbox.connect("row-activated", on_row_activated)
        record.connect(
            "clicked",
            lambda *_: start_selected(rows.get(listbox.get_selected_row())),
        )
        dialog.present(self)

    def _start_gui_recording(self, monitor: bool, target: str | None = None):
        if (
            self._record_proc is not None
            and self._record_proc.poll() is None
        ):
            self.toast("A recording is already active")
            return
        if monitor and not target:
            self._open_monitor_dialog()
            return
        try:
            env = self._preview_command_env()
        except Exception as exc:  # noqa: BLE001 - report in the UI
            self.toast(f"Could not prepare recording settings: {exc}")
            return
        if monitor:
            args = ["record", "--quick", "--monitor", target]
        else:
            target = "region"
            args = ["record", "--quick"]
        try:
            proc = subprocess.Popen(
                self._peel_argv(*args),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
        except Exception as exc:  # noqa: BLE001 - report in the UI
            self.toast(f"Could not start recording: {exc}")
            return
        self._record_proc = proc
        self._record_mode = target
        self._record_state = "starting" if monitor else "selecting"
        self._record_output = ""
        self._record_active_since = None
        self._record_accumulated = 0.0
        self._record_stopping = False
        self._record_started = False
        self._record_wf_pid = None
        self._record_tail = []
        self._record_idle_status = "Idle"
        self._refresh_record_status()
        self._ensure_record_timer()
        threading.Thread(
            target=self._read_record_process, args=(proc,), daemon=True
        ).start()

    def _read_record_process(self, proc: subprocess.Popen):
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    GLib.idle_add(self._on_record_line, proc, line.rstrip("\n"))
        finally:
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError:
                    pass
        code = proc.wait()
        GLib.idle_add(self._on_record_finished, proc, code)

    def _on_record_line(self, proc: subprocess.Popen, line: str) -> bool:
        if proc is not self._record_proc or self._commands_closing:
            return False
        text = line.strip()
        if not text:
            return False
        self._record_tail.append(text)
        self._record_tail = self._record_tail[-12:]
        if text.startswith("[+] Output file:"):
            self._record_output = text.split(":", 1)[1].strip()
            self._refresh_record_status()
        elif text.startswith("[+] Command:"):
            if not self._record_started:
                self._record_started = True
                self._record_active_since = time.monotonic()
                self.toast("Recording started")
            elif (
                self._record_active_since is None
                and self._record_state == "recording"
            ):
                self._record_active_since = time.monotonic()
            if self._record_state not in ("paused", "stopping"):
                self._record_state = "recording"
                self._refresh_record_status()
        return False

    def _on_record_finished(self, proc: subprocess.Popen, code: int) -> bool:
        if proc is not self._record_proc:
            return False
        self._stop_record_timer()
        if (
            self._record_state == "recording"
            and self._record_active_since is not None
        ):
            self._record_accumulated += (
                time.monotonic() - self._record_active_since
            )
        self._record_active_since = None
        started = self._record_started
        stopping = self._record_stopping
        output = self._record_output
        elapsed = self._record_accumulated
        self._record_proc = None
        self._record_wf_pid = None
        if self._commands_closing:
            self._record_state = "idle"
            return False
        saved = False
        output_path = Path(output).expanduser() if output else None
        if started and output_path is not None:
            try:
                saved = output_path.is_file() and output_path.stat().st_size > 0
            except OSError:
                saved = False
        if saved:
            self._record_state = "idle"
            self._record_idle_status = (
                f"Last recording saved: {output} "
                f"({self._format_duration(elapsed)})"
            )
            self.toast(f"Recording saved: {output}")
        elif stopping:
            self._record_state = "idle"
            self._record_idle_status = "Idle"
            self.toast("Recording cancelled")
        else:
            self._record_state = "idle"
            tail = (
                self._record_tail[-1]
                if self._record_tail
                else f"exit status {code}"
            )
            self._record_idle_status = f"Last recording failed: {tail[:160]}"
            self.toast(f"Recording failed: {tail[:160]}")
        self._refresh_record_status()
        return False

    @staticmethod
    def _format_duration(seconds: float) -> str:
        total = max(0, int(seconds))
        hours, rem = divmod(total, 3600)
        minutes, secs = divmod(rem, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        return f"{minutes:02d}:{secs:02d}"

    def _record_elapsed(self) -> float:
        total = self._record_accumulated
        if (
            self._record_state == "recording"
            and self._record_active_since is not None
        ):
            total += time.monotonic() - self._record_active_since
        return max(0.0, total)

    def _ensure_record_timer(self):
        if not self._record_timer_id and not self._commands_closing:
            self._record_timer_id = GLib.timeout_add(
                500, self._record_tick
            )

    def _stop_record_timer(self):
        if self._record_timer_id:
            GLib.source_remove(self._record_timer_id)
            self._record_timer_id = 0

    def _record_tick(self) -> bool:
        self._refresh_record_status()
        if self._record_proc is None or self._commands_closing:
            self._record_timer_id = 0
            return False
        return True

    def _refresh_record_status(self):
        if not hasattr(self, "record_status_row") or self._commands_closing:
            return
        state = self._record_state
        if state == "selecting":
            subtitle = "Selecting region…"
            icon_name = "selection-mode-symbolic"
        elif state == "starting":
            if self._record_mode and self._record_mode != "region":
                subtitle = f"Starting wf-recorder on {self._record_mode}…"
            else:
                subtitle = "Starting wf-recorder…"
            icon_name = "media-record-symbolic"
        elif state in ("recording", "paused", "stopping"):
            if state == "stopping":
                subtitle = "Stopping and saving…"
                icon_name = "media-playback-stop-symbolic"
            else:
                elapsed = self._format_duration(self._record_elapsed())
                label = "Recording" if state == "recording" else "Paused"
                subtitle = f"{label} — {elapsed}"
                if self._record_output:
                    subtitle += f" — {self._record_output}"
                icon_name = (
                    "media-record-symbolic"
                    if state == "recording"
                    else "media-playback-pause-symbolic"
                )
        else:
            subtitle = self._record_idle_status or "Idle"
            icon_name = "media-record-symbolic"
        self.record_status_row.set_subtitle(subtitle)
        self.record_status_icon.set_from_icon_name(icon_name)
        self.record_status_icon.set_opacity(0.45 if state == "idle" else 1.0)

        active = self._record_proc is not None
        for button in self.record_start_buttons:
            button.set_sensitive(not active)
        self.record_pause_button.set_sensitive(
            active
            and self._record_started
            and state in ("recording", "paused")
        )
        self.record_pause_button.set_label(
            "Resume" if state == "paused" else "Pause"
        )
        self.record_stop_button.set_sensitive(active and state != "stopping")

    # ---- GUI forms for peel bin / peel desktop -----------------------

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
