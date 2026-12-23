"""Public option and report models for ``peel bootstrap``."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .distro import Distro
from .package_plan import PackagePlan


class BootstrapAbort(RuntimeError):
    """A fatal bootstrap error; later stages are not run."""


@dataclass
class BootstrapOptions:
    distro: str = "auto"
    dotfiles_url: str | None = None
    dotfiles_dir: Path | None = None
    age_key: Path | None = None
    settings_path: Path | None = None
    repo_dir: Path | None = None
    dry_run: bool = False
    assume_yes: bool = False
    skip_packages: bool = False
    skip_foreign: bool = False
    core_only: bool = False
    skip_dotfiles: bool = False
    skip_peel: bool = False
    skip_generate: bool = False
    skip_services: bool = False
    skip_root_helper: bool = False
    skip_shell: bool = False
    skip_post_scripts: bool = False


@dataclass
class BootstrapReport:
    distro: Distro | None = None
    plan: PackagePlan | None = None
    warnings: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return not self.failures and not self.cancelled
