"""Distro-native package installation for ``peel bootstrap``."""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .package_plan import PackagePlan, unique
from .runner import CommandRunner
from .util import result_detail

AUR_YAY_URL = "https://aur.archlinux.org/yay-bin.git"


@dataclass
class PackageInstallResult:
    ok: bool = True
    command: list[str] = field(default_factory=list)
    detail: str = ""
    skipped: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)


class PackageInstaller:
    """Thin wrapper around pacman, dnf and apt-get with dry-run support."""

    def __init__(self, runner: CommandRunner, family: str):
        self.runner = runner
        self.family = family
        self.apt_updated = False

    @property
    def _dry_run(self) -> bool:
        return bool(getattr(self.runner, "dry_run", False))

    def _sudo(self) -> list[str]:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return []
        return ["sudo"]

    def _env(self) -> dict[str, str] | None:
        if self.family == "debian":
            env = os.environ.copy()
            env["DEBIAN_FRONTEND"] = "noninteractive"
            return env
        return None

    def update_index(self) -> PackageInstallResult:
        if self.family != "debian" or self.apt_updated:
            return PackageInstallResult()
        apt_get = self.runner.which("apt-get") or "apt-get"
        result = self.runner.run(
            [*self._sudo(), apt_get, "update"],
            env=self._env(),
        )
        self.apt_updated = True
        if result.returncode != 0:
            return PackageInstallResult(
                ok=False,
                command=result.argv,
                detail=result_detail(result),
            )
        return PackageInstallResult(command=result.argv)

    def _filter_apt(self, packages: list[str]) -> tuple[list[str], list[str]]:
        if self._dry_run:
            return list(packages), []
        apt_cache = self.runner.which("apt-cache")
        if not apt_cache:
            return list(packages), []
        available: list[str] = []
        skipped: list[str] = []
        for package in packages:
            result = self.runner.run(
                [apt_cache, "show", "--no-all-versions", package],
                capture=True,
            )
            if result.returncode == 0 and result.stdout.strip():
                available.append(package)
            else:
                skipped.append(package)
        return available, skipped

    def install_native(self, packages: list[str]) -> PackageInstallResult:
        packages = unique(packages)
        if not packages:
            return PackageInstallResult()
        if self.family == "debian":
            updated = self.update_index()
            if not updated.ok:
                return updated
            available, skipped = self._filter_apt(packages)
            if not available:
                return PackageInstallResult(
                    ok=True,
                    skipped=skipped,
                    detail="no installable apt packages in the list",
                    messages=[
                        "No mapped packages are available in apt; skipped "
                        + ", ".join(skipped[:8])
                        + (" ..." if len(skipped) > 8 else "")
                    ]
                    if skipped
                    else [],
                )
            command = [
                *self._sudo(),
                self.runner.which("apt-get") or "apt-get",
                "install",
                "-y",
                *available,
            ]
            result = self.runner.run(command, env=self._env())
            return PackageInstallResult(
                ok=result.returncode == 0,
                command=result.argv,
                detail=result_detail(result),
                skipped=skipped,
            )
        if self.family == "fedora":
            dnf = self.runner.which("dnf") or "dnf"
            command = [
                *self._sudo(),
                dnf,
                "install",
                "-y",
                "--skip-unavailable",
                *packages,
            ]
            result = self.runner.run(command)
            return PackageInstallResult(
                ok=result.returncode == 0,
                command=result.argv,
                detail=result_detail(result),
            )
        # Arch (and any pacman-like default)
        pacman = self.runner.which("pacman") or "pacman"
        command = [
            *self._sudo(),
            pacman,
            "-S",
            "--needed",
            "--noconfirm",
            *packages,
        ]
        result = self.runner.run(command)
        return PackageInstallResult(
            ok=result.returncode == 0,
            command=result.argv,
            detail=result_detail(result),
        )

    def _install_yay(self) -> PackageInstallResult:
        if not self._dry_run:
            tmp = Path(tempfile.mkdtemp(prefix="peel-yay-"))
            try:
                clone = self.runner.run(
                    ["git", "clone", AUR_YAY_URL, str(tmp / "yay-bin")]
                )
                if clone.returncode != 0:
                    return PackageInstallResult(
                        ok=False,
                        command=clone.argv,
                        detail=result_detail(clone),
                    )
                build = self.runner.run(
                    ["makepkg", "-si", "--noconfirm"],
                    cwd=tmp / "yay-bin",
                )
                if build.returncode != 0:
                    return PackageInstallResult(
                        ok=False,
                        command=build.argv,
                        detail=result_detail(build),
                    )
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            return PackageInstallResult(command=clone.argv)
        # Dry-run: print the two commands without touching the filesystem.
        clone = self.runner.run(
            ["git", "clone", AUR_YAY_URL, "/tmp/peel-yay/yay-bin"]
        )
        build = self.runner.run(
            ["makepkg", "-si", "--noconfirm"], cwd="/tmp/peel-yay/yay-bin"
        )
        return PackageInstallResult(command=build.argv or clone.argv)

    def install_foreign(self, packages: list[str]) -> PackageInstallResult:
        packages = unique(packages)
        if not packages or self.family != "arch":
            return PackageInstallResult()
        yay = self.runner.which("yay")
        if not yay:
            built = self._install_yay()
            if not built.ok:
                return built
            yay = self.runner.which("yay") or "yay"
        command = [yay, "-S", "--needed", "--noconfirm", *packages]
        result = self.runner.run(command)
        return PackageInstallResult(
            ok=result.returncode == 0,
            command=result.argv,
            detail=result_detail(result),
        )


def install_plan(
    installer: PackageInstaller,
    plan: PackagePlan,
    *,
    skip_foreign: bool = False,
) -> list[PackageInstallResult]:
    results: list[PackageInstallResult] = []
    if plan.native:
        results.append(installer.install_native(plan.native))
    if plan.foreign and not skip_foreign and plan.family == "arch":
        results.append(installer.install_foreign(plan.foreign))
    return results


__all__ = [
    "AUR_YAY_URL",
    "PackageInstallResult",
    "PackageInstaller",
    "install_plan",
]
