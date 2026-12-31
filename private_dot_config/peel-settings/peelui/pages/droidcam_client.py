"""DroidCam client launch, listener retry and process control."""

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



class DroidCamClientMixin:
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
