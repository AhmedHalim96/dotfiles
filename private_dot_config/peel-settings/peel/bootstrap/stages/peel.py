"""Peel CLI installation and output-generation stages."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from ..context import BootstrapContext
from ..models import BootstrapAbort
from ..util import result_detail, system_python


def install_app_icons(ctx: BootstrapContext, repo: Path) -> list[Path]:
    """Install the bundled Peel Settings icon into the user's icon theme."""
    source_root = repo / "peelui/assets/hicolor"
    data_home = Path(
        os.environ.get("XDG_DATA_HOME") or (ctx.home / ".local/share")
    ).expanduser()
    dest_root = data_home / "icons/hicolor"
    if not source_root.is_dir():
        ctx.detail("Application icon assets were not found; skipping")
        return []
    if ctx.options.dry_run:
        ctx.detail(f"Would install application icons at {dest_root}")
        return []
    written: list[Path] = []
    for source in sorted(source_root.rglob("*.png")):
        target = dest_root / source.relative_to(source_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        written.append(target)
    if written:
        ctx.detail(f"Installed application icons at {dest_root}")
    gtk_update = ctx.runner.which("gtk-update-icon-cache")
    if written and gtk_update:
        ctx.runner.run([gtk_update, "-f", "-t", str(dest_root)])
    return written


def stage_peel(ctx: BootstrapContext) -> None:
    ctx.begin("Peel CLI")
    if ctx.options.skip_peel:
        ctx.skip("peel install disabled")
        return
    repo = ctx.peel_repo
    if not ctx.options.dry_run and not (repo / "setup.py").is_file():
        raise BootstrapAbort(
            f"Peel checkout not found at {repo}; apply dotfiles first or "
            "pass --dotfiles-dir"
        )
    pipx = ctx.runner.which("pipx")
    if not pipx and ctx.options.dry_run:
        pipx = "pipx"
    if not pipx:
        raise BootstrapAbort(
            "pipx was not found on PATH; install it (or use --skip-peel) "
            "and re-run peel bootstrap"
        )
    result = ctx.runner.run(
        [pipx, "install", "--editable", str(repo), "--force"]
    )
    if result.returncode != 0:
        ctx.detail(
            "pipx install --force failed; replacing the existing peel "
            "environment"
        )
        ctx.runner.run([pipx, "uninstall", "peel"])
        retry = ctx.runner.run([pipx, "install", "--editable", str(repo)])
        if retry.returncode != 0:
            raise BootstrapAbort(
                f"pipx install failed: {result_detail(retry)}"
            )
    install_app_icons(ctx, repo)
    source = repo / "completions/_peel"
    zsh_dir = Path(
        os.environ.get("ZDOTDIR") or (ctx.home / ".config/zsh")
    ).expanduser()
    completion = zsh_dir / "completions/_peel"
    if not source.is_file():
        if ctx.options.dry_run:
            ctx.detail(f"Would link {completion} -> {source}")
        return
    if ctx.options.dry_run:
        ctx.detail(f"Would link {completion} -> {source}")
    else:
        completion.parent.mkdir(parents=True, exist_ok=True)
        current_ok = False
        if completion.is_symlink():
            try:
                current_ok = completion.resolve() == source.resolve()
            except OSError:
                current_ok = False
        if not current_ok and (completion.is_symlink() or completion.exists()):
            completion.unlink()
        if not completion.exists() and not completion.is_symlink():
            completion.symlink_to(source)
        ctx.detail(f"Linked Zsh completion at {completion}")


def stage_generate(ctx: BootstrapContext) -> None:
    ctx.begin("Generating Peel outputs")
    if ctx.options.skip_generate:
        ctx.skip("generation disabled")
        return
    repo = ctx.peel_repo
    script = repo / "gen_config.py"
    if not ctx.options.dry_run and not script.is_file():
        raise BootstrapAbort(
            f"Generator not found at {script}; is the Peel checkout present?"
        )
    command = [
        system_python(),
        str(script),
        "--skip-hooks",
        "--no-system-commit",
    ]
    if ctx.settings_path is not None:
        command.extend(["--settings", str(ctx.settings_path)])
    result = ctx.runner.run(command)
    if result.returncode != 0:
        raise BootstrapAbort(
            f"Peel generation failed: {result_detail(result)}"
        )
    if ctx.options.dry_run:
        ctx.detail(f"Would generate outputs from {repo}")
    else:
        ctx.detail(f"Generated outputs from {repo}")


__all__ = ["install_app_icons", "stage_generate", "stage_peel"]
