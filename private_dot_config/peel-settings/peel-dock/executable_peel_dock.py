#!/usr/bin/env python3
"""Peel dock entrypoint: GTK3 + gtk-layer-shell bottom dock for Mango.

The dock is a layer-shell service controlled by Peel Settings. It stays out of
the way (only a thin bottom reveal strip is mapped while hidden), slides in on
bottom-edge hover, magnifies icons under the pointer and writes nothing to disk.
Configuration and palette are reloaded live with SIGHUP.
"""

from __future__ import annotations

import sys
from pathlib import Path

DOCK_DIR = Path(__file__).resolve().parent
REPO_DIR = DOCK_DIR.parent
for _path in (str(DOCK_DIR), str(REPO_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from peeldock.app import PeelDock, main  # noqa: E402
from peeldock.config import (  # noqa: E402,F401 - compatibility re-exports
    CONFIG_PATH,
    DEFAULT_DOCK,
    DEFAULT_ITEMS,
    FALLBACK_COLORS,
    THEME_PATH,
    log,
    normalize_config,
    parse_color,
)

if __name__ == "__main__":
    sys.exit(main(sys.argv))
