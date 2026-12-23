"""Peel GTK bar configuration, stylesheet and systemd user unit.

The implementation is split into config, style/popup sections and service
modules; this package keeps the historical ``peelgen.generators.bar_gtk``
import surface.
"""

from __future__ import annotations

from .config import CONFIG_FILE, SERVICE_NAME, STYLE_FILE, bar_config
from .popup import popup_style as _popup_style
from .service import bar_service
from .style import bar_style

__all__ = [
    "CONFIG_FILE",
    "SERVICE_NAME",
    "STYLE_FILE",
    "_popup_style",
    "bar_config",
    "bar_service",
    "bar_style",
]
