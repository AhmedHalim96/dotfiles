"""Shared state, output helpers and preparation for bootstrap stages."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Callable, TextIO

from .distro import Distro, UnsupportedDistro, resolve_distro
from .models import BootstrapAbort, BootstrapOptions, BootstrapReport
from .package_install import PackageInstaller
from .package_plan import PACKAGE_DATA, family_config
from .runner import CommandRunner
from .util import PROJECT_ROOT, expand_path


class BootstrapContext:
    """Mutable run state shared by every stage."""

    def __init__(
        self,
        options: BootstrapOptions,
        *,
        runner: CommandRunner,
        out: TextIO,
        err: TextIO,
        confirm: Callable[[str], bool] | None,
        home: Path,
        os_release_path: Path,
        euid: int,
    ):
        self.options = options
        self.runner = runner
        self.out = out
        self.err = err
        self.confirm = confirm
        self.home = home
        self.os_release_path = os_release_path
        self.euid = euid
        self.report = BootstrapReport()
        self.distro: Distro | None = None
        self.family_cfg: dict = {}
        self.installer: PackageInstaller | None = None
        self.dotfiles_url = ""
        self.dotfiles_dir = home / ".local/share/chezmoi"
        self.age_key = home / ".config/chezmoi/key.txt"
        self.source_dir: Path | None = None
        self.peel_repo: Path = options.repo_dir or PROJECT_ROOT
        self.settings_path: Path | None = None

    # ---- output -------------------------------------------------------

    def say(self, message: str) -> None:
        print(message, file=self.out)

    def detail(self, message: str) -> None:
        for line in str(message).splitlines():
            print(f"    {line}", file=self.out)

    def warn(self, message: str) -> None:
        self.report.warnings.append(message)
        print(f"warning: {message}", file=self.err)

    def fail(self, message: str) -> None:
        self.report.failures.append(message)
        print(f"error: {message}", file=self.err)

    def begin(self, title: str) -> None:
        print(f"\n==> {title}", file=self.out, flush=True)

    def skip(self, reason: str) -> None:
        self.detail(f"skipped ({reason})")

    # ---- preparation / preview ---------------------------------------

    def prepare(self) -> None:
        if self.euid == 0:
            raise BootstrapAbort(
                "Do not run peel bootstrap as root. Run it as your normal user; "
                "sudo is used only for package and system steps."
            )
        try:
            self.distro = resolve_distro(
                self.options.distro, path=self.os_release_path
            )
        except UnsupportedDistro as exc:
            raise BootstrapAbort(str(exc)) from exc
        self.report.distro = self.distro
        self.family_cfg = family_config(self.distro.family, PACKAGE_DATA)
        self.installer = PackageInstaller(self.runner, self.distro.family)
        dotfiles = PACKAGE_DATA.get("dotfiles") or {}
        self.dotfiles_url = (
            self.options.dotfiles_url
            or dotfiles.get("url")
            or "https://github.com/AhmedHalim96/dotfiles.git"
        )
        default_dir = dotfiles.get("default_dir") or "~/.local/share/chezmoi"
        self.dotfiles_dir = expand_path(
            self.options.dotfiles_dir or default_dir, self.home
        )
        self.age_key = expand_path(
            self.options.age_key or "~/.config/chezmoi/key.txt", self.home
        )
        self.source_dir = (
            self.dotfiles_dir if self.dotfiles_dir.exists() else None
        )
        if self.options.settings_path is not None:
            self.settings_path = expand_path(
                self.options.settings_path, self.home
            )
        else:
            self.settings_path = None
        self.peel_repo = (
            expand_path(self.options.repo_dir, self.home)
            if self.options.repo_dir is not None
            else PROJECT_ROOT
        )

    def preview(self) -> None:
        assert self.distro is not None
        self.say("Peel bootstrap")
        self.detail(
            f"Distro: {self.distro.pretty_name} "
            f"(family={self.distro.family}, "
            f"manager={self.family_cfg.get('package_manager')})"
        )
        dotfiles_state = (
            "existing checkout"
            if self.source_dir is not None
            else ("would clone" if self.options.dry_run else "clone")
        )
        if self.options.skip_dotfiles:
            dotfiles_state = "skipped (--skip-dotfiles)"
        self.detail(f"Dotfiles: {self.dotfiles_dir} ({dotfiles_state})")
        if not self.options.skip_dotfiles:
            self.detail(f"Age key: {self.age_key}")
        if self.options.skip_packages:
            packages_state = "skipped (--skip-packages)"
        elif self.options.core_only:
            packages_state = "core set only (--core-only)"
        else:
            packages_state = "core set + dotfiles manifests"
        self.detail(f"Packages: {packages_state}")
        stages = ["base tools", "dotfiles checkout", "packages"]
        stages += ["apply dotfiles", "peel CLI", "post-apply", "generate"]
        stages += ["root helper", "services", "login shell"]
        self.detail("Stages: " + ", ".join(stages))
        if self.options.dry_run:
            self.detail("Dry run: no changes will be made.")

    def ask_confirmation(self) -> bool:
        if self.confirm is not None:
            return bool(self.confirm("Apply this bootstrap plan?"))
        if not sys.stdin.isatty():
            print(
                "warning: stdin is not a terminal; pass --yes to apply this plan",
                file=self.err,
            )
            return False
        try:
            answer = input("Proceed? [y/N] ").strip().casefold()
        except EOFError:
            return False
        return answer in ("y", "yes")

    def load_settings(self) -> dict:
        path = self.settings_path
        if path is None:
            path = self.peel_repo / "settings.json"
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return loaded if isinstance(loaded, dict) else {}
