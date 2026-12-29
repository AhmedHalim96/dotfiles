#!/usr/bin/env python3
"""Backend-aware notification actions for eww widgets.

Usage: notify-ctl.py toggle-dnd|clear-all|toggle-drawer|open-drawer|close-drawer
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_DIR = Path(
    os.environ.get("PEEL_SETTINGS_DIR")
    or (Path.home() / ".config/peel-settings")
)
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from peelbar.notifications.bridge import action_main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(action_main())
