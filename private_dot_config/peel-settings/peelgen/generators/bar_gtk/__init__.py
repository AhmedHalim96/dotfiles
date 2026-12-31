"""Notification overlay configuration and stylesheet.

The package keeps the historical ``peelgen.generators.bar_gtk`` import
surface, but only generates the shared overlay config/style consumed by
``peel-notify-ui.service``.
"""

from __future__ import annotations

from .config import CONFIG_FILE, STYLE_FILE, bar_config
from .popup import popup_style as _popup_style
from .style import bar_style

__all__ = [
    "CONFIG_FILE",
    "STYLE_FILE",
    "_popup_style",
    "bar_config",
    "bar_style",
]
