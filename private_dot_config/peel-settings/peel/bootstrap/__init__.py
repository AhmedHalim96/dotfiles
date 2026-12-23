"""Cross-distro bootstrap for restoring a Peel desktop from dotfiles.

Public entry points live here so the CLI can import them from one place::

    from peel.bootstrap import BootstrapOptions, run_bootstrap
"""

from __future__ import annotations

from .core import (
    BootstrapAbort,
    BootstrapOptions,
    BootstrapReport,
    SUPPORTED_FAMILIES,
    run_bootstrap,
)
from .distro import (
    Distro,
    UnsupportedDistro,
    detect_distro,
    distro_for_family,
    family_for,
    parse_os_release,
    resolve_distro,
)
from .package_install import PackageInstallResult, PackageInstaller
from .package_plan import (
    PACKAGE_DATA,
    PackagePlan,
    family_config,
    package_install_hint,
    resolve_package_plan,
)
from .runner import CommandFailed, CommandResult, CommandRunner

__all__ = [
    "BootstrapAbort",
    "BootstrapOptions",
    "BootstrapReport",
    "CommandFailed",
    "CommandResult",
    "CommandRunner",
    "Distro",
    "PACKAGE_DATA",
    "PackageInstallResult",
    "PackageInstaller",
    "PackagePlan",
    "SUPPORTED_FAMILIES",
    "UnsupportedDistro",
    "detect_distro",
    "distro_for_family",
    "family_config",
    "family_for",
    "package_install_hint",
    "parse_os_release",
    "resolve_distro",
    "resolve_package_plan",
    "run_bootstrap",
]
