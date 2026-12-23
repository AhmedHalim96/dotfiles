"""Base-tool and package installation stages."""

from __future__ import annotations

import time
from pathlib import Path

from ..context import BootstrapContext
from ..package_install import install_plan
from ..package_plan import (
    PACKAGE_DATA,
    PackagePlan,
    absent_base_tools,
    resolve_package_plan,
)


def stage_base(ctx: BootstrapContext) -> None:
    ctx.begin("Base tools")
    if ctx.options.skip_packages:
        ctx.skip("packages disabled")
        return
    if ctx.options.skip_dotfiles:
        ctx.skip("dotfiles disabled; base tools are included in packages")
        return
    assert ctx.installer is not None
    base = list(ctx.family_cfg.get("base") or [])
    missing = absent_base_tools(ctx.runner, base)
    if not missing:
        ctx.detail("git, age and chezmoi are already available")
        return
    ctx.detail("Installing base tools: " + ", ".join(missing))
    result = ctx.installer.install_native(missing)
    if not result.ok:
        ctx.warn(f"Base tool install failed: {result.detail}")
    elif result.skipped:
        ctx.warn(
            "Some base packages are unavailable: " + ", ".join(result.skipped)
        )


def stage_packages(ctx: BootstrapContext) -> None:
    ctx.begin("Packages")
    if ctx.options.skip_packages:
        ctx.skip("packages disabled")
        return
    assert ctx.installer is not None
    assert ctx.distro is not None
    source = (
        ctx.source_dir
        if ctx.source_dir is not None and ctx.source_dir.is_dir()
        else None
    )
    plan = resolve_package_plan(
        ctx.distro.family,
        source,
        core_only=ctx.options.core_only,
        skip_foreign=ctx.options.skip_foreign,
        data=PACKAGE_DATA,
    )
    ctx.report.plan = plan
    if (
        plan.missing_manifest
        and not ctx.options.core_only
        and not ctx.options.skip_dotfiles
    ):
        if ctx.options.dry_run and source is None:
            ctx.detail(
                "Preview uses the built-in core set; dotfiles manifests "
                "will be used after the checkout is cloned."
            )
        else:
            ctx.warn(
                f"Package manifest {plan.missing_manifest} is missing; "
                "installing the built-in core set instead."
            )
    ctx.detail(
        f"Source: {plan.source}; native={len(plan.native)}, "
        f"foreign/AUR={len(plan.foreign)}"
    )
    if plan.unmapped:
        ctx.detail(
            f"{len(plan.unmapped)} Arch package(s) have no "
            f"{ctx.distro.family} mapping and will be skipped"
        )
        if plan.manual:
            ctx.detail("Manual/source builds: " + ", ".join(plan.manual))
        report_path = write_unmapped_report(ctx, plan)
        if report_path is not None:
            ctx.detail(f"Unmapped package list: {report_path}")
    if ctx.options.skip_foreign and plan.foreign:
        ctx.detail(
            f"Skipping {len(plan.foreign)} foreign/AUR package(s) "
            "(--skip-foreign)"
        )
    results = install_plan(
        ctx.installer,
        plan,
        skip_foreign=ctx.options.skip_foreign,
    )
    for result in results:
        for message in result.messages:
            ctx.warn(message)
        if result.skipped:
            shown = ", ".join(result.skipped[:12])
            more = (
                f" (+{len(result.skipped) - 12} more)"
                if len(result.skipped) > 12
                else ""
            )
            ctx.detail(f"Unavailable in {plan.manager}: {shown}{more}")
        if not result.ok:
            ctx.fail(
                f"Package installation failed ({plan.manager}): {result.detail}"
            )
    write_packages_marker(ctx)


def write_unmapped_report(
    ctx: BootstrapContext, plan: PackagePlan
) -> Path | None:
    if not plan.unmapped or ctx.options.dry_run:
        return None
    assert ctx.distro is not None
    state = ctx.home / ".local/state/peel-bootstrap"
    try:
        state.mkdir(parents=True, exist_ok=True)
        path = state / f"unmapped-{ctx.distro.family}.txt"
        path.write_text("\n".join(plan.unmapped) + "\n", encoding="utf-8")
    except OSError:
        return None
    return path


def write_packages_marker(ctx: BootstrapContext) -> None:
    if ctx.options.dry_run:
        return
    marker = ctx.home / ".local/state/peel-bootstrap/packages.done"
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(
            f"installed by peel bootstrap {int(time.time())}\n",
            encoding="utf-8",
        )
    except OSError as exc:
        ctx.warn(f"Could not write package marker {marker}: {exc}")


__all__ = [
    "stage_base",
    "stage_packages",
    "write_packages_marker",
    "write_unmapped_report",
]
