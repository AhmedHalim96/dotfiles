"""Render helpers for the eww bar.

Pure standard-library code so change detection can be tested without GTK.
The notification overlay's generated config/style also lives under
``~/.config/peel-bar`` but is handled by the notification runtime helpers.
"""

from __future__ import annotations

from .generators.eww import (
    SETTINGS_FILE as EWW_SETTINGS_FILE,
    TOKENS_FILE as EWW_TOKENS_FILE,
    WINDOWS_FILE as EWW_WINDOWS_FILE,
    tokens_scss,
    windows_yuck,
)
from .schema import TargetDirs


def bar_render_outputs(settings: dict) -> dict[str, str]:
    """Return the setting-dependent generated files for the eww bar."""
    return {
        "eww_tokens": tokens_scss(settings),
        "eww_windows": windows_yuck(settings),
    }


def bar_render_changed(previous: dict, target: dict) -> bool:
    """Whether an Apply changes what the eww bar renders."""
    return bar_render_outputs(previous) != bar_render_outputs(target)


def bar_render_files_current(dirs: TargetDirs, settings: dict) -> bool:
    """Whether the eww bar's generated files already match the saved settings."""
    expected = bar_render_outputs(settings)
    paths = {
        "eww_tokens": dirs.eww / EWW_TOKENS_FILE,
        "eww_windows": dirs.eww / EWW_WINDOWS_FILE,
    }
    for key, path in paths.items():
        try:
            if path.read_text(encoding="utf-8") != expected[key]:
                return False
        except (OSError, UnicodeDecodeError):
            return False
    try:
        (dirs.eww / EWW_SETTINGS_FILE).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return True
