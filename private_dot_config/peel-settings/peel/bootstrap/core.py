"""Compatibility facade for the split ``peel bootstrap`` implementation.

The restore flow lives in :mod:`peel.bootstrap.engine` and the stage modules
under :mod:`peel.bootstrap.stages`; this module keeps the original import
surface stable.
"""

from __future__ import annotations

from .distro import SUPPORTED_FAMILIES
from .engine import run_bootstrap
from .models import BootstrapAbort, BootstrapOptions, BootstrapReport
from .stages.dotfiles import POST_APPLY_SCRIPTS

__all__ = [
    "BootstrapAbort",
    "BootstrapOptions",
    "BootstrapReport",
    "POST_APPLY_SCRIPTS",
    "SUPPORTED_FAMILIES",
    "run_bootstrap",
]
