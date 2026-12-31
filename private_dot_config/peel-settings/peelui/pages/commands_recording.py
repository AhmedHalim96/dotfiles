"""Tools page background peel actions and recording process control."""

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



class CommandsRecordingMixin:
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
