"""DroidCam page construction, device selection and settings."""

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
    ROTATION_LABELS,
    ROTATION_VALUES,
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
    normalize_rotation,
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



class DroidCamUIMixin:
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

        rotation_row = Adw.ActionRow(
            title="Rotation",
            subtitle=(
                "Rotate the preview and recordings clockwise; applies to "
                "the next feed started"
            ),
        )
        self._droidcam_rotation_values = list(ROTATION_VALUES)
        self.droidcam_rotation_dropdown = Gtk.DropDown.new_from_strings(
            [ROTATION_LABELS[value] for value in self._droidcam_rotation_values]
        )
        self.droidcam_rotation_dropdown.set_valign(Gtk.Align.CENTER)
        self.droidcam_rotation_dropdown.connect(
            "notify::selected",
            lambda *_: self.mark_dirty("droidcam"),
        )
        rotation_row.add_suffix(self.droidcam_rotation_dropdown)
        group.add(rotation_row)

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
        rotation_index = self.droidcam_rotation_dropdown.get_selected()
        rotation = (
            self._droidcam_rotation_values[rotation_index]
            if 0 <= rotation_index < len(self._droidcam_rotation_values)
            else 0
        )
        return {
            "mode": mode,
            "ip": self.droidcam_ip_row.get_text_value(),
            "port": port,
            "size": self.droidcam_size_row.get_text_value(),
            "device": self._droidcam_selected_device(),
            "record_dir": self.droidcam_record_dir_row.get_text_value()
            or DEFAULT_RECORD_DIR,
            "rotation": rotation,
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
        rotation = normalize_rotation(dc.get("rotation", 0))
        self.droidcam_rotation_dropdown.set_selected(
            self._droidcam_rotation_values.index(rotation)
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
