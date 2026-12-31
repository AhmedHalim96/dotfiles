"""Defaults, target directories and the settings sanitizer.

The implementation is split into :mod:`~peelgen.schema.defaults`,
:mod:`~peelgen.schema.targets` and :mod:`~peelgen.schema.sanitize`; this
module keeps the historical import surface.
"""

from __future__ import annotations

from .defaults import (
    COLOR_VARS,
    DEFAULT_COMMANDS,
    DEFAULT_DOCK,
    DEFAULT_DOCK_ITEMS,
    DEFAULT_DROIDCAM,
    DEFAULT_LAUNCHER,
    DEFAULTS,
    FONT_SIZES,
    MANGO_COLOR_KEYS,
    MODULE_VARS,
    NOTIFY_URGENCIES,
    RADII,
    RECORD_CODECS,
    RECORD_CONTAINERS,
    RECORD_PIXEL_FORMATS,
    RECORD_PRESETS,
    RECORD_WEBM_AUDIO_CODEC,
    RECORD_WEBM_CODEC,
    record_codec_for_container,
    SCHEME_MODES,
    SCHEME_PREFERS,
    SCHEME_TYPES,
    SCREENSHOT_FORMATS,
)
from .sanitize import (
    _clean_dock_item,
    _layout_from_legacy,
    _modules_from_layouts,
    _sanitize_commands,
    _sanitize_dock,
    _sanitize_droidcam,
    _sanitize_layout,
    load_settings,
    normalize_mango_binding,
    sanitize,
)
from .targets import TargetDirs, floorp_profile_dirs, resolve_floorp

__all__ = [
    "COLOR_VARS",
    "DEFAULT_COMMANDS",
    "DEFAULT_DOCK",
    "DEFAULT_DOCK_ITEMS",
    "DEFAULT_DROIDCAM",
    "DEFAULT_LAUNCHER",
    "DEFAULTS",
    "FONT_SIZES",
    "MANGO_COLOR_KEYS",
    "MODULE_VARS",
    "NOTIFY_URGENCIES",
    "RADII",
    "RECORD_CODECS",
    "RECORD_CONTAINERS",
    "RECORD_PIXEL_FORMATS",
    "RECORD_PRESETS",
    "RECORD_WEBM_AUDIO_CODEC",
    "RECORD_WEBM_CODEC",
    "record_codec_for_container",
    "SCHEME_MODES",
    "SCHEME_PREFERS",
    "SCHEME_TYPES",
    "SCREENSHOT_FORMATS",
    "TargetDirs",
    "floorp_profile_dirs",
    "load_settings",
    "normalize_mango_binding",
    "resolve_floorp",
    "sanitize",
]
