#!/usr/bin/env python3
"""Stream notification status for the eww control center.

The active backend is read from settings.json: ``gtk`` streams state from the
Peel notification daemon, while ``swaync`` proxies ``swaync-client -swb``.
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

from peelbar.notifications.bridge import status_main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(status_main())
