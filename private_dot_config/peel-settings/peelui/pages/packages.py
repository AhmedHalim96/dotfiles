"""Packages page: maintenance, package management, auto updates and reminders.

The page implementation is split across focused mixin modules; this module
composes them into the public :class:`PackagesPageMixin` and re-exports the
shared constants and row model.
"""

from __future__ import annotations

from .packages_actions import PackagesActionsMixin
from .packages_build import PackagesBuildMixin
from .packages_catalog import PackagesCatalogMixin
from .packages_controls import PackagesControlsMixin
from .packages_events import PackagesEventsMixin
from .packages_progress import PackagesProgressMixin
from .packages_shared import (
    PACKAGE_CONTEXT_ACTIONS,
    PACKAGE_FILTER_LABELS,
    PACKAGE_FILTER_MODES,
    PACKAGE_PROGRESS_ACTION_KINDS,
    PackageRow,
)
from .packages_status import PackagesStatusMixin
from .packages_updates_ui import PackagesUpdatesUIMixin
from .packages_worker import PackagesWorkerMixin


class PackagesPageMixin(
    PackagesBuildMixin,
    PackagesUpdatesUIMixin,
    PackagesCatalogMixin,
    PackagesActionsMixin,
    PackagesStatusMixin,
    PackagesControlsMixin,
    PackagesEventsMixin,
    PackagesProgressMixin,
    PackagesWorkerMixin,
):
    pass
