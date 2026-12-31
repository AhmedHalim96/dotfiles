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



from .droidcam_ui import DroidCamUIMixin
from .droidcam_client import DroidCamClientMixin
from .droidcam_feed import DroidCamFeedMixin


class DroidCamPageMixin(DroidCamUIMixin, DroidCamClientMixin, DroidCamFeedMixin):
    pass
