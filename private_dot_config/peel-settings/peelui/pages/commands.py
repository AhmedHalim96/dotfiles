"""Tools tab: settings for the peel CLI command modules."""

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



from .commands_ui import CommandsUIMixin
from .commands_recording import CommandsRecordingMixin
from .commands_dialogs import CommandsDialogsMixin


class CommandsPageMixin(CommandsUIMixin, CommandsRecordingMixin, CommandsDialogsMixin):
    pass
