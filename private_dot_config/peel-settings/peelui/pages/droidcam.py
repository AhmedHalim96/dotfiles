"""DroidCam page: headless client, listener and camera preview/recording."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from ..droidcam import (
    DEFAULT_RECORD_DIR,
    MODE_ADB,
    MODE_LABELS,
    MODE_VALUES,
    MODE_WIFI,
    build_droidcam_command,
    camera_device_choices,
    camera_record_path,
    find_droidcam_cli,
    find_preview_player,
    format_elapsed,
    host_combined_command,
    host_preview_command,
    host_record_command,
    is_stream_active,
    list_camera_devices,
    preview_stdin_command,
    read_client_log_tail,
    read_droidcam_config,
    resolve_connection,
    resolve_device,
    terminate_process_group,
)
from ..widgets import NumberRow, TextRow

CLIENT_RETRY_AFTER = 12.0
RETRY_BACKOFF = 3.0
POLL_MS = 500
FORCE_STOP_SECONDS = 4


class DroidCamPageMixin:
    # ---- Build -------------------------------------------------------

    def build_droidcam_page(self):
        self._droidcam_devices: list[dict] = []
        self._droidcam_device_values: list[str] = [""]
        self._droidcam_device_guard = False
        self._droidcam_closing = False
        self._droidcam_client_proc: subprocess.Popen | None = None
        self._droidcam_client_log_path: str | None = None
        self._droidcam_client_started_at = 0.0
        self._droidcam_client_error = ""
        self._droidcam_active_device = ""
        self._droidcam_active_connection: dict = {}
        self._droidcam_listening = False
        self._droidcam_next_retry = 0.0
        self._droidcam_feed_proc: subprocess.Popen | None = None
        self._droidcam_feed_player: subprocess.Popen | None = None
        self._droidcam_feed_kind = ""
        self._droidcam_feed_output = ""
        self._droidcam_feed_started_at = 0.0
        self._droidcam_feed_stopping = False
        self._droidcam_stop_client_pending = False
        self._droidcam_feed_log_path: str | None = None
        self._droidcam_feed_idle_status = "Idle"
        self._droidcam_poll_timer_id = 0
        self._droidcam_feed_force_timer_id = 0

        return self.make_page(
            [
                self.build_droidcam_connection_group(),
                self.build_droidcam_feed_group(),
                self.build_droidcam_auto_group(),
            ]
        )

    def _droidcam_text_row(self, title: str, value: str):
        return TextRow(title, value, lambda: self.mark_dirty("droidcam"))

    def _droidcam_switch_row(self, title: str, subtitle: str):
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        row.connect("notify::active", lambda *_: self.mark_dirty("droidcam"))
        return row

    def build_droidcam_connection_group(self):
        dc = self.settings.get("droidcam") or {}
        group = Adw.PreferencesGroup(
            title="DroidCam",
            description=(
                "Connect the headless, video-only droidcam-cli client to the "
                "DroidCam phone app and write its stream into a v4l2loopback "
                "camera. Blank Wi-Fi IP/size fields fall back to the read-only "
                "~/.config/droidcam defaults."
            ),
        )
        self.droidcam_connection_group = group

        self._droidcam_mode_values = list(MODE_VALUES)
        mode_row = Adw.ActionRow(
            title="Connection",
            subtitle=(
                "Wi-Fi/LAN connects to the phone IP; USB uses adb port "
                "forwarding on 127.0.0.1"
            ),
        )
        self.droidcam_mode_dropdown = Gtk.DropDown.new_from_strings(
            [MODE_LABELS[mode] for mode in self._droidcam_mode_values]
        )
        self.droidcam_mode_dropdown.set_valign(Gtk.Align.CENTER)
        self.droidcam_mode_dropdown.connect(
            "notify::selected", self._on_droidcam_mode_changed
        )
        mode_row.add_suffix(self.droidcam_mode_dropdown)
        group.add(mode_row)

        self.droidcam_ip_row = self._droidcam_text_row(
            "Phone IP address (Wi-Fi)", str(dc.get("ip") or "")
        )
        group.add(self.droidcam_ip_row)

        self.droidcam_port_row = NumberRow(
            "Port",
            "DroidCam app port (default 4747)",
            float(dc.get("port", 4747)),
            1,
            65535,
            1,
            0,
            lambda: self.mark_dirty("droidcam"),
        )
        group.add(self.droidcam_port_row)

        self.droidcam_size_row = self._droidcam_text_row(
            "Video size (WxH, blank = phone default)",
            str(dc.get("size") or ""),
        )
        group.add(self.droidcam_size_row)

        self.droidcam_device_row = Adw.ActionRow(
            title="Loopback device",
            subtitle="v4l2loopback device DroidCam writes into",
        )
        device_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        device_box.set_valign(Gtk.Align.CENTER)
        self.droidcam_device_dropdown = Gtk.DropDown.new_from_strings(
            ["Auto (DroidCam loopback device)"]
        )
        self.droidcam_device_dropdown.set_valign(Gtk.Align.CENTER)
        self.droidcam_device_dropdown.connect(
            "notify::selected", self._on_droidcam_device_changed
        )
        self.droidcam_refresh_devices_button = Gtk.Button(
            label="Refresh",
            tooltip_text="Detect v4l2loopback devices again",
        )
        self.droidcam_refresh_devices_button.set_valign(Gtk.Align.CENTER)
        self.droidcam_refresh_devices_button.connect(
            "clicked", self._on_droidcam_refresh_devices_clicked
        )
        device_box.append(self.droidcam_device_dropdown)
        device_box.append(self.droidcam_refresh_devices_button)
        self.droidcam_device_row.add_suffix(device_box)
        group.add(self.droidcam_device_row)

        self.droidcam_status_row = Adw.ActionRow(
            title="Connection status", subtitle="Not running"
        )
        self.droidcam_status_icon = Gtk.Image.new_from_icon_name(
            "camera-web-symbolic"
        )
        self.droidcam_status_icon.set_opacity(0.45)
        self.droidcam_status_row.add_prefix(self.droidcam_status_icon)
        group.add(self.droidcam_status_row)

        start_row = Adw.ActionRow(
            title="Start DroidCam",
            subtitle=(
                "Run droidcam-cli in the background; it connects when the "
                "phone app is available"
            ),
        )
        start_buttons = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=6
        )
        start_buttons.set_valign(Gtk.Align.CENTER)
        self.droidcam_start_button = Gtk.Button(label="Start DroidCam")
        self.droidcam_start_button.connect(
            "clicked", self._on_droidcam_start_clicked
        )
        self.droidcam_stop_all_button = Gtk.Button(label="Stop DroidCam")
        self.droidcam_stop_all_button.connect(
            "clicked", self._on_droidcam_stop_all_clicked
        )
        start_buttons.append(self.droidcam_start_button)
        start_buttons.append(self.droidcam_stop_all_button)
        start_row.add_suffix(start_buttons)
        group.add(start_row)

        listen_row = Adw.ActionRow(
            title="Listen until connected",
            subtitle=(
                "Retry the client until the loopback stream appears, then "
                "start the automatic feed options below"
            ),
        )
        self.droidcam_listen_button = Gtk.Button(label="Listen until connected")
        self.droidcam_listen_button.set_valign(Gtk.Align.CENTER)
        self.droidcam_listen_button.connect(
            "clicked", self._on_droidcam_listen_clicked
        )
        listen_row.add_suffix(self.droidcam_listen_button)
        group.add(listen_row)
        return group

    def build_droidcam_feed_group(self):
        dc = self.settings.get("droidcam") or {}
        group = Adw.PreferencesGroup(
            title="Camera feed",
            description=(
                "View the active loopback stream with mpv or ffplay, record an "
                "MP4 with ffmpeg, or do both at once. Stop finalizes the "
                "recording; stopping or closing the window saves it too."
            ),
        )
        self.droidcam_feed_group = group

        self.droidcam_record_dir_row = self._droidcam_text_row(
            "Recording folder",
            str(dc.get("record_dir") or DEFAULT_RECORD_DIR),
        )
        group.add(self.droidcam_record_dir_row)

        self.droidcam_feed_buttons: list[Gtk.Button] = []
        feed_actions = (
            (
                "view",
                "View camera feed",
                "Open the loopback stream in a preview window",
                "View",
            ),
            (
                "record",
                "Record camera feed",
                "Save an MP4 clip into the recording folder",
                "Record",
            ),
            (
                "view_record",
                "View and record",
                "Show the preview while writing the MP4 at the same time",
                "View & Record",
            ),
        )
        for kind, title, subtitle, label in feed_actions:
            row = Adw.ActionRow(title=title, subtitle=subtitle)
            button = Gtk.Button(label=label)
            button.set_valign(Gtk.Align.CENTER)
            button.connect(
                "clicked", self._on_droidcam_feed_clicked, kind
            )
            row.add_suffix(button)
            group.add(row)
            self.droidcam_feed_buttons.append(button)

        stop_row = Adw.ActionRow(
            title="Stop camera feed",
            subtitle="Stop viewing/recording; the client stays running",
        )
        self.droidcam_stop_feed_button = Gtk.Button(label="Stop feed")
        self.droidcam_stop_feed_button.set_valign(Gtk.Align.CENTER)
        self.droidcam_stop_feed_button.connect(
            "clicked", self._on_droidcam_stop_feed_clicked
        )
        stop_row.add_suffix(self.droidcam_stop_feed_button)
        group.add(stop_row)

        self.droidcam_feed_status_row = Adw.ActionRow(
            title="Feed status", subtitle="Idle"
        )
        self.droidcam_feed_status_icon = Gtk.Image.new_from_icon_name(
            "media-record-symbolic"
        )
        self.droidcam_feed_status_icon.set_opacity(0.45)
        self.droidcam_feed_status_row.add_prefix(self.droidcam_feed_status_icon)
        group.add(self.droidcam_feed_status_row)
        return group

    def build_droidcam_auto_group(self):
        dc = self.settings.get("droidcam") or {}
        group = Adw.PreferencesGroup(
            title="When the listener connects",
            description=(
                "Saved with Apply and used by 'Listen until connected'. The "
                "manual View/Record buttons always use the values currently "
                "shown on this page."
            ),
        )
        self.droidcam_listen_preview_switch = self._droidcam_switch_row(
            "View camera feed automatically",
            "Open the preview as soon as the listener sees the stream",
        )
        group.add(self.droidcam_listen_preview_switch)
        self.droidcam_listen_record_switch = self._droidcam_switch_row(
            "Record camera feed automatically",
            "Start an MP4 recording as soon as the listener sees the stream",
        )
        group.add(self.droidcam_listen_record_switch)
        return group

    # ---- Device choices / UI values ----------------------------------

    def _droidcam_selected_device(self) -> str:
        if not hasattr(self, "droidcam_device_dropdown"):
            return ""
        index = self.droidcam_device_dropdown.get_selected()
        if 0 <= index < len(self._droidcam_device_values):
            return self._droidcam_device_values[index]
        return ""

    def _droidcam_refresh_devices(self, current: str | None = None) -> None:
        if current is None:
            current = self._droidcam_selected_device()
        devices = list_camera_devices()
        self._droidcam_devices = devices
        choices = camera_device_choices(devices, current)
        self._droidcam_device_values = [value for value, _label in choices]
        labels = [label for _value, label in choices]
        model = Gtk.StringList.new(labels)
        self._droidcam_device_guard = True
        try:
            self.droidcam_device_dropdown.set_model(model)
            index = (
                self._droidcam_device_values.index(current)
                if current in self._droidcam_device_values
                else 0
            )
            self.droidcam_device_dropdown.set_selected(index)
        finally:
            self._droidcam_device_guard = False
        loopbacks = len(choices) - 1
        self.droidcam_device_row.set_subtitle(
            f"{loopbacks} loopback camera(s) detected; "
            "v4l2loopback device DroidCam writes into"
        )

    def _on_droidcam_refresh_devices_clicked(self, *_button) -> None:
        self._droidcam_refresh_devices()
        count = max(0, len(self._droidcam_device_values) - 1)
        self.toast(
            f"Found {count} loopback camera"
            + ("" if count == 1 else "s")
            if count
            else "No DroidCam loopback camera found"
        )
        self._droidcam_refresh_status()

    def _on_droidcam_mode_changed(self, *_args) -> None:
        self._droidcam_sync_mode_controls()
        self.mark_dirty("droidcam")

    def _on_droidcam_device_changed(self, *_args) -> None:
        if self._droidcam_device_guard:
            return
        self.mark_dirty("droidcam")
        self._droidcam_refresh_status()

    def _droidcam_sync_mode_controls(self) -> None:
        if not hasattr(self, "droidcam_mode_dropdown"):
            return
        index = self.droidcam_mode_dropdown.get_selected()
        mode = (
            self._droidcam_mode_values[index]
            if 0 <= index < len(self._droidcam_mode_values)
            else MODE_WIFI
        )
        self.droidcam_ip_row.set_sensitive(mode == MODE_WIFI)

    def _droidcam_update_config_hint(self) -> None:
        if not hasattr(self, "droidcam_connection_group"):
            return
        base = (
            "Connect the headless, video-only droidcam-cli client to the "
            "DroidCam phone app and write its stream into a v4l2loopback "
            "camera. Blank Wi-Fi IP/size fields fall back to the read-only "
            "~/.config/droidcam defaults."
        )
        config = read_droidcam_config()
        bits = []
        if config.get("ip"):
            bits.append(f"IP {config['ip']}")
        if config.get("port"):
            bits.append(f"port {config['port']}")
        if config.get("size"):
            bits.append(f"size {config['size']}")
        if bits:
            base += " Saved GUI defaults: " + ", ".join(bits) + "."
        self.droidcam_connection_group.set_description(base)

    def _droidcam_ui_settings(self) -> dict:
        mode_index = self.droidcam_mode_dropdown.get_selected()
        mode = (
            self._droidcam_mode_values[mode_index]
            if 0 <= mode_index < len(self._droidcam_mode_values)
            else MODE_WIFI
        )
        try:
            port = int(round(self.droidcam_port_row.get_value()))
        except (TypeError, ValueError):
            port = 4747
        return {
            "mode": mode,
            "ip": self.droidcam_ip_row.get_text_value(),
            "port": port,
            "size": self.droidcam_size_row.get_text_value(),
            "device": self._droidcam_selected_device(),
            "record_dir": self.droidcam_record_dir_row.get_text_value()
            or DEFAULT_RECORD_DIR,
            "listen_preview": bool(
                self.droidcam_listen_preview_switch.get_active()
            ),
            "listen_record": bool(
                self.droidcam_listen_record_switch.get_active()
            ),
        }

    # ---- Populate / collect ------------------------------------------

    def populate_droidcam(self, settings: dict):
        dc = settings.get("droidcam") or {}
        mode = str(dc.get("mode") or MODE_WIFI)
        if mode not in self._droidcam_mode_values:
            mode = MODE_WIFI
        self.droidcam_mode_dropdown.set_selected(
            self._droidcam_mode_values.index(mode)
        )
        self.droidcam_ip_row.set_text_value(str(dc.get("ip") or ""))
        try:
            port = int(dc.get("port", 4747))
        except (TypeError, ValueError):
            port = 4747
        self.droidcam_port_row.set_value(float(port))
        self.droidcam_size_row.set_text_value(str(dc.get("size") or ""))
        self._droidcam_refresh_devices(str(dc.get("device") or ""))
        self.droidcam_record_dir_row.set_text_value(
            str(dc.get("record_dir") or DEFAULT_RECORD_DIR)
        )
        self.droidcam_listen_preview_switch.set_active(
            bool(dc.get("listen_preview", True))
        )
        self.droidcam_listen_record_switch.set_active(
            bool(dc.get("listen_record", False))
        )
        self._droidcam_sync_mode_controls()
        self._droidcam_update_config_hint()
        self._droidcam_refresh_status()

    def collect_droidcam(self, data: dict):
        ui = self._droidcam_ui_settings()
        dc = data.setdefault("droidcam", {})
        dc.update(ui)

    # ---- Launch helpers ----------------------------------------------

    def _droidcam_launch_config(self) -> dict:
        ui = self._droidcam_ui_settings()
        config = read_droidcam_config()
        resolved = resolve_connection(
            ui["mode"], ui["ip"], ui["port"], ui["size"], config
        )
        devices = list_camera_devices()
        self._droidcam_devices = devices
        selected = ui["device"]
        camera = resolve_device(selected, devices)
        if camera is None and selected:
            for candidate in devices:
                if candidate.get("path") == selected:
                    camera = candidate
                    break
        if camera is None:
            raise ValueError(
                "No DroidCam loopback camera found; load v4l2loopback or "
                "press Refresh"
            )
        resolved["device"] = camera["path"]
        resolved["config"] = config
        return resolved

    def _droidcam_prepare_launch(self) -> tuple[str, dict]:
        cli = find_droidcam_cli()
        if not cli:
            raise ValueError(
                "droidcam-cli was not found on PATH; install the DroidCam "
                "Linux client first"
            )
        return cli, self._droidcam_launch_config()

    def _droidcam_cleanup_client_log(self) -> None:
        path = self._droidcam_client_log_path
        self._droidcam_client_log_path = None
        if path:
            try:
                Path(path).unlink()
            except OSError:
                pass

    def _droidcam_cleanup_feed_log(self) -> None:
        path = self._droidcam_feed_log_path
        self._droidcam_feed_log_path = None
        if path:
            try:
                Path(path).unlink()
            except OSError:
                pass

    def _droidcam_read_log(self, path: str | None) -> tuple[list[str], str]:
        return read_client_log_tail(path)

    def _droidcam_current_client_hint(self) -> str:
        if self._droidcam_client_error:
            return self._droidcam_client_error
        lines, hint = self._droidcam_read_log(self._droidcam_client_log_path)
        if hint:
            return hint
        return lines[-1] if lines else ""

    def _droidcam_launch_client(self, prepared=None) -> subprocess.Popen:
        cli, config = prepared or self._droidcam_prepare_launch()
        command = build_droidcam_command(
            config["mode"],
            config["ip"],
            config["port"],
            config["size"],
            config["device"],
            executable=cli,
        )
        self._droidcam_cleanup_client_log()
        try:
            fd, log_path = tempfile.mkstemp(
                prefix="peel-droidcam-", suffix=".log"
            )
            os.close(fd)
        except OSError as exc:
            raise ValueError(
                f"Could not create DroidCam client log: {exc}"
            ) from exc
        try:
            with open(log_path, "wb") as log:
                proc = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
        except Exception as exc:  # noqa: BLE001 - shown as a UI toast
            try:
                Path(log_path).unlink()
            except OSError:
                pass
            raise ValueError(f"Could not start droidcam-cli: {exc}") from exc
        self._droidcam_client_proc = proc
        self._droidcam_client_log_path = log_path
        self._droidcam_client_started_at = time.monotonic()
        self._droidcam_client_error = ""
        self._droidcam_active_device = config["device"]
        self._droidcam_active_connection = dict(config)
        self._droidcam_ensure_timer()
        self._droidcam_refresh_status()
        return proc

    def _droidcam_stop_client(self) -> None:
        proc = self._droidcam_client_proc
        if proc is not None:
            if proc.poll() is None:
                terminate_process_group(proc, signal.SIGTERM)
                try:
                    proc.wait(timeout=0.4)
                except subprocess.TimeoutExpired:
                    terminate_process_group(proc, signal.SIGKILL)
                    try:
                        proc.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        pass
            self._droidcam_client_proc = None
        self._droidcam_active_device = ""
        self._droidcam_active_connection = {}
        self._droidcam_cleanup_client_log()

    def _droidcam_handle_client_exit(self) -> None:
        proc = self._droidcam_client_proc
        if proc is None or proc.poll() is None:
            return
        lines, hint = self._droidcam_read_log(self._droidcam_client_log_path)
        self._droidcam_client_error = hint or (lines[-1] if lines else "")
        self._droidcam_client_proc = None
        self._droidcam_active_device = ""
        self._droidcam_active_connection = {}
        self._droidcam_cleanup_client_log()
        was_listening = self._droidcam_listening
        if self._droidcam_feed_proc is not None:
            self._droidcam_feed_idle_status = "Camera client stopped"
            self._droidcam_request_stop_feed()
        if not was_listening:
            detail = self._droidcam_client_error
            message = "DroidCam client stopped"
            if detail:
                message += f": {detail[:140]}"
            self.toast(message)

    # ---- Timer / poll -------------------------------------------------

    def _droidcam_ensure_timer(self) -> None:
        if self._droidcam_poll_timer_id or self._droidcam_closing:
            return
        self._droidcam_poll_timer_id = GLib.timeout_add(
            POLL_MS, self._droidcam_poll_tick
        )

    def _droidcam_stop_timer(self) -> None:
        if self._droidcam_poll_timer_id:
            GLib.source_remove(self._droidcam_poll_timer_id)
            self._droidcam_poll_timer_id = 0

    def _droidcam_clear_force_timer(self) -> None:
        if self._droidcam_feed_force_timer_id:
            GLib.source_remove(self._droidcam_feed_force_timer_id)
            self._droidcam_feed_force_timer_id = 0

    def _droidcam_poll_tick(self) -> bool:
        if self._droidcam_closing:
            self._droidcam_poll_timer_id = 0
            return False
        now = time.monotonic()
        client = self._droidcam_client_proc
        if client is not None and client.poll() is not None:
            self._droidcam_handle_client_exit()
        feed = self._droidcam_feed_proc
        if feed is not None:
            player = self._droidcam_feed_player
            if (
                self._droidcam_feed_kind == "view_record"
                and player is not None
                and player.poll() is not None
                and feed.poll() is None
            ):
                self._droidcam_request_stop_feed()
            if feed.poll() is not None:
                self._droidcam_handle_feed_exit()
        if self._droidcam_listening:
            self._droidcam_listener_tick(now)
        self._droidcam_refresh_status()
        if not (
            self._droidcam_client_proc is not None
            or self._droidcam_listening
            or self._droidcam_feed_proc is not None
        ):
            self._droidcam_poll_timer_id = 0
            return False
        return True

    def _droidcam_listener_tick(self, now: float) -> None:
        device = self._droidcam_active_device
        if not device:
            try:
                _cli, config = self._droidcam_prepare_launch()
            except ValueError as exc:
                self._droidcam_listening = False
                self._droidcam_client_error = str(exc)
                self.toast(f"DroidCam listener stopped: {exc}")
                return
            device = config["device"]
        if is_stream_active(device):
            self._droidcam_listening = False
            self._droidcam_next_retry = 0.0
            self._droidcam_start_auto_feed(device)
            self.toast("DroidCam connected")
            return
        proc = self._droidcam_client_proc
        if proc is not None:
            if now - self._droidcam_client_started_at >= CLIENT_RETRY_AFTER:
                lines, hint = self._droidcam_read_log(
                    self._droidcam_client_log_path
                )
                self._droidcam_client_error = hint or (
                    lines[-1] if lines else ""
                )
                self._droidcam_stop_client()
                self._droidcam_next_retry = now + RETRY_BACKOFF
            return
        if now < self._droidcam_next_retry:
            return
        try:
            self._droidcam_launch_client()
        except ValueError as exc:
            self._droidcam_listening = False
            self._droidcam_client_error = str(exc)
            self.toast(f"Could not start DroidCam listener: {exc}")

    # ---- Actions ------------------------------------------------------

    def _on_droidcam_start_clicked(self, *_button) -> None:
        if self._droidcam_closing:
            return
        try:
            self._droidcam_launch_client()
        except ValueError as exc:
            self.toast(str(exc))
            return
        self.toast("Starting DroidCam client…")
        self._droidcam_refresh_status()

    def _on_droidcam_listen_clicked(self, *_button) -> None:
        if self._droidcam_closing:
            return
        if self._droidcam_listening:
            self.toast("Already listening for DroidCam")
            return
        try:
            prepared = self._droidcam_prepare_launch()
        except ValueError as exc:
            self.toast(str(exc))
            return
        if self._droidcam_client_proc is None or (
            self._droidcam_client_proc.poll() is not None
        ):
            try:
                self._droidcam_launch_client(prepared)
            except ValueError as exc:
                self.toast(str(exc))
                return
        self._droidcam_listening = True
        self._droidcam_next_retry = 0.0
        self._droidcam_ensure_timer()
        self._droidcam_refresh_status()
        self.toast("Listening for DroidCam camera…")

    def _on_droidcam_stop_all_clicked(self, *_button) -> None:
        self._droidcam_stop_all(notify=True)

    def _droidcam_stop_all(self, notify: bool = False) -> None:
        self._droidcam_listening = False
        self._droidcam_next_retry = 0.0
        if self._droidcam_feed_proc is not None:
            # Keep the client producing frames briefly so ffmpeg can finish
            # writing the MP4 cleanly, then stop it after the feed exits.
            self._droidcam_stop_client_pending = True
            self._droidcam_request_stop_feed()
            if notify:
                self.toast("Stopping DroidCam…")
        else:
            self._droidcam_stop_client_pending = False
            self._droidcam_stop_client()
            self._droidcam_client_error = ""
            if notify:
                self.toast("Stopped DroidCam")
        self._droidcam_refresh_status()

    def _on_droidcam_feed_clicked(self, _button, kind: str) -> None:
        if self._droidcam_closing:
            return
        try:
            self._droidcam_start_feed(kind)
        except ValueError as exc:
            self.toast(str(exc))

    def _on_droidcam_stop_feed_clicked(self, *_button) -> None:
        if self._droidcam_feed_proc is None:
            return
        self._droidcam_request_stop_feed()
        self.toast("Stopping camera feed…")

    def _droidcam_device_for_status(self) -> str:
        if (
            self._droidcam_client_proc is not None
            and self._droidcam_active_device
        ):
            return self._droidcam_active_device
        try:
            return self._droidcam_launch_config()["device"]
        except ValueError:
            selected = self._droidcam_selected_device()
            return selected

    def _droidcam_start_auto_feed(self, device: str) -> None:
        if self._droidcam_feed_proc is not None:
            return
        ui = self._droidcam_ui_settings()
        preview = bool(ui["listen_preview"])
        record = bool(ui["listen_record"])
        if preview and record:
            kind = "view_record"
        elif record:
            kind = "record"
        elif preview:
            kind = "view"
        else:
            return
        try:
            self._droidcam_start_feed(kind, device=device, notify=False)
        except ValueError as exc:
            self.toast(f"Automatic camera feed failed: {exc}")

    def _droidcam_start_feed(
        self,
        kind: str,
        device: str | None = None,
        notify: bool = True,
    ):
        if self._droidcam_feed_proc is not None:
            if notify:
                self.toast("Camera feed is already active")
            return
        if kind not in ("view", "record", "view_record"):
            raise ValueError(f"Unsupported camera feed mode: {kind}")
        ui = self._droidcam_ui_settings()
        device = device or self._droidcam_device_for_status()
        if not device:
            raise ValueError(
                "No DroidCam loopback camera selected; press Refresh"
            )
        if not is_stream_active(device):
            raise ValueError(
                "Camera stream is not active yet; start DroidCam and wait "
                "until it connects"
            )

        ffmpeg_path = shutil.which("ffmpeg")
        player = find_preview_player()
        if kind in ("record", "view_record") and not ffmpeg_path:
            raise ValueError("ffmpeg was not found on PATH")
        if kind in ("view", "view_record") and player is None:
            raise ValueError("mpv or ffplay was not found on PATH")

        output: Path | None = None
        if kind in ("record", "view_record"):
            output = camera_record_path(ui["record_dir"])
            try:
                output.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise ValueError(
                    f"Could not create recording folder: {exc}"
                ) from exc

        self._droidcam_cleanup_feed_log()
        try:
            fd, log_path = tempfile.mkstemp(
                prefix="peel-droidcam-feed-", suffix=".log"
            )
            os.close(fd)
        except OSError as exc:
            raise ValueError(
                f"Could not create camera feed log: {exc}"
            ) from exc
        proc: subprocess.Popen | None = None
        player_proc: subprocess.Popen | None = None
        try:
            if kind == "view":
                assert player is not None
                command = host_preview_command(device, player[0], player[1])
                with open(log_path, "wb") as log:
                    proc = subprocess.Popen(
                        command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=log,
                        start_new_session=True,
                    )
            elif kind == "record":
                assert ffmpeg_path is not None and output is not None
                command = host_record_command(device, output, ffmpeg_path)
                with open(log_path, "wb") as log:
                    proc = subprocess.Popen(
                        command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=log,
                        start_new_session=True,
                    )
            else:
                assert (
                    ffmpeg_path is not None
                    and player is not None
                    and output is not None
                )
                command = host_combined_command(device, output, ffmpeg_path)
                with open(log_path, "wb") as log:
                    proc = subprocess.Popen(
                        command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=log,
                        start_new_session=True,
                    )
                try:
                    player_proc = subprocess.Popen(
                        preview_stdin_command(player[0], player[1]),
                        stdin=proc.stdout,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        process_group=proc.pid,
                    )
                finally:
                    if proc.stdout is not None:
                        proc.stdout.close()
        except Exception as exc:  # noqa: BLE001 - shown as a UI toast
            if proc is not None and proc.poll() is None:
                terminate_process_group(proc, signal.SIGTERM)
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    terminate_process_group(proc, signal.SIGKILL)
            try:
                Path(log_path).unlink()
            except OSError:
                pass
            raise ValueError(f"Could not start camera feed: {exc}") from exc

        self._droidcam_feed_proc = proc
        self._droidcam_feed_player = player_proc
        self._droidcam_feed_kind = kind
        self._droidcam_feed_output = str(output) if output is not None else ""
        self._droidcam_feed_started_at = time.monotonic()
        self._droidcam_feed_stopping = False
        self._droidcam_feed_log_path = log_path
        self._droidcam_feed_idle_status = "Idle"
        self._droidcam_clear_force_timer()
        self._droidcam_ensure_timer()
        self._droidcam_refresh_status()
        if notify:
            if kind == "view":
                self.toast("Viewing camera feed")
            elif kind == "record":
                self.toast(f"Recording camera feed: {output}")
            else:
                self.toast(f"Viewing and recording: {output}")
        return proc

    def _droidcam_request_stop_feed(self) -> None:
        proc = self._droidcam_feed_proc
        if proc is None or proc.poll() is not None:
            return
        if self._droidcam_feed_stopping:
            return
        self._droidcam_feed_stopping = True
        terminate_process_group(proc, signal.SIGINT)
        self._droidcam_clear_force_timer()
        self._droidcam_feed_force_timer_id = GLib.timeout_add_seconds(
            FORCE_STOP_SECONDS, self._droidcam_force_stop_feed, proc
        )
        self._droidcam_ensure_timer()
        self._droidcam_refresh_status()

    def _droidcam_force_stop_feed(
        self, proc: subprocess.Popen, stage: int = 1
    ) -> bool:
        self._droidcam_feed_force_timer_id = 0
        if proc is self._droidcam_feed_proc and proc.poll() is None:
            if stage == 1:
                terminate_process_group(proc, signal.SIGTERM)
                self._droidcam_feed_force_timer_id = (
                    GLib.timeout_add_seconds(
                        3, self._droidcam_force_stop_feed, proc, 2
                    )
                )
            else:
                terminate_process_group(proc, signal.SIGKILL)
        return False

    def _droidcam_handle_feed_exit(self) -> None:
        proc = self._droidcam_feed_proc
        if proc is None:
            return
        code = proc.poll()
        if code is None:
            return
        player = self._droidcam_feed_player
        if player is not None:
            if player.poll() is None:
                try:
                    terminate_process_group(player, signal.SIGTERM)
                except OSError:
                    pass
            try:
                player.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                try:
                    player.kill()
                except OSError:
                    pass
        kind = self._droidcam_feed_kind
        output = self._droidcam_feed_output
        stopping = self._droidcam_feed_stopping
        elapsed = max(0.0, time.monotonic() - self._droidcam_feed_started_at)
        lines, hint = self._droidcam_read_log(self._droidcam_feed_log_path)
        saved = False
        if kind in ("record", "view_record") and output:
            try:
                path = Path(output)
                saved = path.is_file() and path.stat().st_size > 0
                if not saved and path.exists():
                    path.unlink()
            except OSError:
                saved = False
        if kind in ("record", "view_record"):
            if saved:
                self._droidcam_feed_idle_status = (
                    f"Last recording saved: {output} "
                    f"({format_elapsed(elapsed)})"
                )
                self.toast(f"Recording saved: {output}")
            elif stopping:
                self._droidcam_feed_idle_status = "Recording cancelled"
                self.toast("Recording cancelled")
            else:
                tail = hint or (lines[-1] if lines else f"exit status {code}")
                self._droidcam_feed_idle_status = (
                    f"Last recording failed: {tail[:160]}"
                )
                self.toast(f"Recording failed: {tail[:160]}")
        else:
            if stopping or code == 0:
                self._droidcam_feed_idle_status = "Viewer closed"
            else:
                tail = hint or (lines[-1] if lines else f"exit status {code}")
                self._droidcam_feed_idle_status = f"Preview stopped: {tail[:160]}"
                self.toast(f"Preview stopped: {tail[:160]}")
        self._droidcam_clear_force_timer()
        self._droidcam_cleanup_feed_log()
        self._droidcam_feed_proc = None
        self._droidcam_feed_player = None
        self._droidcam_feed_kind = ""
        self._droidcam_feed_output = ""
        self._droidcam_feed_stopping = False
        if self._droidcam_stop_client_pending:
            self._droidcam_stop_client_pending = False
            self._droidcam_stop_client()
            self._droidcam_client_error = ""
        self._droidcam_refresh_status()

    # ---- Status / controls -------------------------------------------

    def _droidcam_refresh_status(self) -> None:
        if not hasattr(self, "droidcam_status_row") or self._droidcam_closing:
            return
        client = self._droidcam_client_proc
        client_running = client is not None and client.poll() is None
        feed = self._droidcam_feed_proc
        feed_active = feed is not None
        device = self._droidcam_device_for_status()
        stream_active = bool(device) and is_stream_active(device)

        if client_running:
            config = self._droidcam_active_connection
            if stream_active:
                conn_subtitle = f"Connected — streaming on {device}"
                status_icon = "camera-web-symbolic"
            elif self._droidcam_listening:
                hint = self._droidcam_current_client_hint()
                conn_subtitle = "Listening for camera"
                if hint:
                    conn_subtitle += f" — {hint[:110]}"
                status_icon = "network-transmit-receive-symbolic"
            else:
                mode = config.get("mode", MODE_WIFI)
                if mode == MODE_ADB:
                    target = f"ADB port {config.get('port', 4747)}"
                else:
                    target = (
                        f"{config.get('ip') or 'phone'}:"
                        f"{config.get('port', 4747)}"
                    )
                conn_subtitle = f"Connecting to {target}…"
                hint = self._droidcam_current_client_hint()
                if hint:
                    conn_subtitle += f" — {hint[:110]}"
                status_icon = "network-transmit-receive-symbolic"
        elif self._droidcam_listening:
            conn_subtitle = "Listening for camera — waiting to retry"
            hint = self._droidcam_client_error
            if hint:
                conn_subtitle += f" — {hint[:110]}"
            status_icon = "network-transmit-receive-symbolic"
        elif stream_active:
            conn_subtitle = f"Camera stream active on {device}"
            status_icon = "camera-web-symbolic"
        else:
            conn_subtitle = "Not running"
            if self._droidcam_client_error:
                conn_subtitle = (
                    f"Stopped — {self._droidcam_client_error[:110]}"
                )
            status_icon = "camera-web-symbolic"

        self.droidcam_status_row.set_subtitle(conn_subtitle)
        self.droidcam_status_icon.set_from_icon_name(status_icon)
        self.droidcam_status_icon.set_opacity(
            1.0 if (client_running or self._droidcam_listening or stream_active)
            else 0.45
        )

        if feed_active:
            elapsed = format_elapsed(
                max(0.0, time.monotonic() - self._droidcam_feed_started_at)
            )
            kind = self._droidcam_feed_kind
            if self._droidcam_feed_stopping:
                if kind in ("record", "view_record"):
                    feed_subtitle = "Stopping and saving recording…"
                else:
                    feed_subtitle = "Stopping preview…"
                feed_icon = "media-playback-stop-symbolic"
            elif kind == "view":
                feed_subtitle = f"Viewing — {elapsed}"
                feed_icon = "camera-web-symbolic"
            elif kind == "record":
                feed_subtitle = f"Recording — {elapsed}"
                if self._droidcam_feed_output:
                    feed_subtitle += f" — {self._droidcam_feed_output}"
                feed_icon = "media-record-symbolic"
            else:
                feed_subtitle = f"Viewing and recording — {elapsed}"
                if self._droidcam_feed_output:
                    feed_subtitle += f" — {self._droidcam_feed_output}"
                feed_icon = "media-record-symbolic"
            feed_opacity = 1.0
        else:
            feed_subtitle = self._droidcam_feed_idle_status or "Idle"
            feed_icon = "media-record-symbolic"
            feed_opacity = 0.45
        self.droidcam_feed_status_row.set_subtitle(feed_subtitle)
        self.droidcam_feed_status_icon.set_from_icon_name(feed_icon)
        self.droidcam_feed_status_icon.set_opacity(feed_opacity)

        self.droidcam_start_button.set_sensitive(
            not client_running
            and not self._droidcam_listening
            and not self._droidcam_stop_client_pending
        )
        self.droidcam_stop_all_button.set_sensitive(
            bool(client_running or self._droidcam_listening or feed_active)
        )
        self.droidcam_listen_button.set_sensitive(
            not self._droidcam_listening
            and not self._droidcam_stop_client_pending
        )
        feed_ready = stream_active and not feed_active
        for button in self.droidcam_feed_buttons:
            button.set_sensitive(feed_ready)
        self.droidcam_stop_feed_button.set_sensitive(
            feed_active and not self._droidcam_feed_stopping
        )

    # ---- Shutdown -----------------------------------------------------

    def _shutdown_droidcam(self) -> None:
        self._droidcam_closing = True
        self._droidcam_listening = False
        self._droidcam_next_retry = 0.0
        self._droidcam_stop_timer()
        self._droidcam_clear_force_timer()
        proc = self._droidcam_feed_proc
        if proc is not None and proc.poll() is None:
            terminate_process_group(proc, signal.SIGINT)
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                terminate_process_group(proc, signal.SIGTERM)
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    terminate_process_group(proc, signal.SIGKILL)
                    try:
                        proc.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        pass
        player = self._droidcam_feed_player
        if player is not None and player.poll() is None:
            try:
                terminate_process_group(player, signal.SIGTERM)
            except OSError:
                pass
            try:
                player.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                try:
                    player.kill()
                except OSError:
                    pass
        self._droidcam_cleanup_feed_log()
        self._droidcam_feed_proc = None
        self._droidcam_feed_player = None
        self._droidcam_feed_kind = ""
        self._droidcam_feed_output = ""
        self._droidcam_feed_stopping = False
        self._droidcam_stop_client_pending = False
        self._droidcam_stop_client()
