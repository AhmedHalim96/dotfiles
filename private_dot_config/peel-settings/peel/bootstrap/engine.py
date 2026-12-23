"""Bootstrap orchestration: prepare, run each stage in order, summarise."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable

from .context import BootstrapContext
from .models import BootstrapAbort, BootstrapOptions
from .runner import CommandRunner
from .stages.dotfiles import (
    stage_age_key,
    stage_apply,
    stage_dotfiles_source,
    stage_post_scripts,
)
from .stages.packages import stage_base, stage_packages
from .stages.peel import stage_generate, stage_peel
from .stages.system import stage_root_helper, stage_services, stage_shell


def run_engine(ctx: BootstrapContext) -> int:
    try:
        ctx.prepare()
    except BootstrapAbort as exc:
        ctx.fail(str(exc))
        return 1
    try:
        ctx.preview()
        if not (ctx.options.dry_run or ctx.options.assume_yes):
            if not ctx.ask_confirmation():
                ctx.report.cancelled = True
                print("Bootstrap cancelled.", file=ctx.err)
                return 1
        stage_base(ctx)
        stage_dotfiles_source(ctx)
        stage_age_key(ctx)
        stage_packages(ctx)
        stage_apply(ctx)
        stage_peel(ctx)
        stage_post_scripts(ctx)
        stage_generate(ctx)
        stage_root_helper(ctx)
        stage_services(ctx)
        stage_shell(ctx)
    except BootstrapAbort as exc:
        ctx.fail(str(exc))
        summary(ctx)
        return 1
    except KeyboardInterrupt:
        ctx.fail("interrupted")
        summary(ctx)
        return 130
    summary(ctx)
    return 0 if ctx.report.ok else 1


def summary(ctx: BootstrapContext) -> None:
    if ctx.report.warnings:
        print("\nWarnings:", file=ctx.err)
        for item in ctx.report.warnings:
            print(f"  - {item}", file=ctx.err)
    if ctx.report.failures:
        print("\nFailures:", file=ctx.err)
        for item in ctx.report.failures:
            print(f"  - {item}", file=ctx.err)
    print("", file=ctx.out)
    if ctx.report.cancelled:
        return
    if ctx.options.dry_run:
        print("Dry run complete; no changes were made.", file=ctx.out)
    elif ctx.report.failures:
        print(
            "Bootstrap finished with failures. Fix the items above and "
            "re-run peel bootstrap (it is safe to re-run).",
            file=ctx.out,
        )
    else:
        print(
            "Bootstrap complete. Log out and back in to pick up the new "
            "session, then run: peel doctor",
            file=ctx.out,
        )


def run_bootstrap(
    options: BootstrapOptions,
    *,
    runner: CommandRunner | None = None,
    out=None,
    err=None,
    confirm: Callable[[str], bool] | None = None,
    home: Path | str | None = None,
    os_release_path: Path | str | None = None,
    euid: int | None = None,
) -> int:
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    if runner is None:
        runner = CommandRunner(dry_run=options.dry_run, out=out, err=err)
    resolved_home = Path(home).expanduser() if home is not None else Path.home()
    resolved_os_release = (
        Path(os_release_path)
        if os_release_path is not None
        else Path("/etc/os-release")
    )
    effective_uid = int(euid) if euid is not None else os.geteuid()
    ctx = BootstrapContext(
        options,
        runner=runner,
        out=out,
        err=err,
        confirm=confirm,
        home=resolved_home,
        os_release_path=resolved_os_release,
        euid=effective_uid,
    )
    return run_engine(ctx)


__all__ = ["run_bootstrap", "run_engine", "summary"]
