"""DroidCam feed/preview processes, status display and shutdown."""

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



class DroidCamFeedMixin:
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
        rotation = int(ui.get("rotation") or 0)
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
                command = host_preview_command(
                    device, player[0], player[1], rotation
                )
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
                command = host_record_command(
                    device, output, ffmpeg_path, rotation
                )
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
                command = host_combined_command(
                    device, output, ffmpeg_path, rotation
                )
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
