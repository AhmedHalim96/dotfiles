"""Dotfiles checkout, age identity, chezmoi apply and post-apply scripts."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from ..context import BootstrapContext
from ..models import BootstrapAbort
from ..util import PROJECT_ROOT, expand_path, result_detail, write_json

POST_APPLY_SCRIPTS = (
    "run_once_after_20-python-tools.sh",
    "run_onchange_after_30-bin-links.sh",
    "run_onchange_after_40-mime-defaults.sh",
)


def looks_like_dotfiles(path: Path) -> bool:
    return (
        (path / ".repo").is_dir()
        or (path / "private_dot_config").is_dir()
        or (path / ".chezmoiscripts").is_dir()
    )


def has_encrypted_files(source: Path) -> bool:
    if not source.is_dir():
        return False
    try:
        for path in source.rglob("*.age"):
            if ".git" not in path.parts:
                return True
    except OSError:
        return False
    return False


def existing_chezmoi_config(home: Path) -> Path | None:
    config_dir = home / ".config/chezmoi"
    for name in (
        "chezmoi.toml",
        "chezmoi.yaml",
        "chezmoi.yml",
        "chezmoi.json",
    ):
        candidate = config_dir / name
        if candidate.is_file():
            return candidate
    return None


def stage_dotfiles_source(ctx: BootstrapContext) -> None:
    ctx.begin("Dotfiles checkout")
    if ctx.options.skip_dotfiles:
        ctx.skip("dotfiles disabled")
        ctx.source_dir = (
            ctx.dotfiles_dir if ctx.dotfiles_dir.exists() else None
        )
        return
    target = ctx.dotfiles_dir
    if looks_like_dotfiles(target):
        ctx.detail(f"Using existing checkout at {target}")
        ctx.source_dir = target
        return
    if target.exists():
        if not target.is_dir() or any(target.iterdir()):
            raise BootstrapAbort(
                f"{target} exists but does not look like the Dotfiles "
                "checkout; move it aside or pass --dotfiles-dir"
            )
        ctx.detail(f"Cloning {ctx.dotfiles_url} into {target}")
    else:
        ctx.detail(f"Cloning {ctx.dotfiles_url} into {target}")
    git = ctx.runner.which("git")
    if not git and ctx.options.dry_run:
        git = "git"
    if not git:
        raise BootstrapAbort(
            "git is required to clone the dotfiles repository; install git "
            "and re-run peel bootstrap"
        )
    if not ctx.options.dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
    result = ctx.runner.run([git, "clone", ctx.dotfiles_url, str(target)])
    if result.returncode != 0:
        raise BootstrapAbort(
            f"git clone failed: {result_detail(result)}"
        )
    ctx.source_dir = target


def stage_age_key(ctx: BootstrapContext) -> None:
    ctx.begin("Chezmoi age identity")
    if ctx.options.skip_dotfiles:
        ctx.skip("dotfiles disabled")
        return
    key = ctx.age_key
    if not key.is_file():
        source = ctx.source_dir or ctx.dotfiles_dir
        if has_encrypted_files(source):
            raise BootstrapAbort(
                f"chezmoi age identity not found at {key}.\n"
                "Restore it from Bitwarden (secure note: 'chezmoi age "
                "key'), install it with mode 600 at that path, then run "
                "peel bootstrap again."
            )
        if ctx.options.dry_run and not source.is_dir():
            ctx.warn(
                f"No age identity at {key}; restore it from Bitwarden "
                "(secure note: 'chezmoi age key') if the dotfiles contain "
                "encrypted files."
            )
        else:
            ctx.warn(
                f"No age identity at {key} and no encrypted dotfiles were "
                "found; continuing without encryption."
            )
        return
    try:
        mode = stat.S_IMODE(key.stat().st_mode)
    except OSError as exc:
        raise BootstrapAbort(f"Cannot inspect {key}: {exc}") from exc
    if mode != 0o600:
        ctx.detail(f"Setting {key} permissions to 600")
        if not ctx.options.dry_run:
            key.chmod(0o600)
    ctx.detail(f"Using age identity at {key}")


def resolve_peel_repo(ctx: BootstrapContext) -> None:
    live = ctx.home / ".config/peel-settings"
    if ctx.options.repo_dir is not None:
        ctx.peel_repo = expand_path(ctx.options.repo_dir, ctx.home)
    elif (live / "gen_config.py").is_file():
        ctx.peel_repo = live
    elif ctx.options.dry_run and not (ctx.peel_repo / "gen_config.py").is_file():
        ctx.peel_repo = live
    else:
        ctx.peel_repo = PROJECT_ROOT
    if ctx.settings_path is None:
        candidate = ctx.peel_repo / "settings.json"
        if candidate.is_file() or ctx.options.dry_run:
            ctx.settings_path = candidate


def stage_apply(ctx: BootstrapContext) -> None:
    ctx.begin("Applying dotfiles")
    if ctx.options.skip_dotfiles:
        ctx.skip("dotfiles disabled")
        resolve_peel_repo(ctx)
        return
    source = ctx.source_dir or ctx.dotfiles_dir
    if not ctx.options.dry_run and not source.is_dir():
        raise BootstrapAbort(
            f"Dotfiles checkout is missing at {source}; clone it or "
            "remove --skip-dotfiles"
        )
    chezmoi = ctx.runner.which("chezmoi")
    if not chezmoi and ctx.options.dry_run:
        chezmoi = "chezmoi"
    if not chezmoi:
        raise BootstrapAbort(
            "chezmoi is required to apply dotfiles; install chezmoi and "
            "re-run peel bootstrap"
        )
    existing = existing_chezmoi_config(ctx.home)
    if existing is not None:
        ctx.detail(f"Keeping existing chezmoi config at {existing}")
    else:
        config_path = ctx.home / ".config/chezmoi/chezmoi.json"
        if ctx.options.dry_run:
            ctx.detail(f"Would write chezmoi config at {config_path}")
        else:
            payload: dict = {
                "sourceDir": str(source),
                "destDir": str(ctx.home),
                "git": {
                    "autoadd": True,
                    "autocommit": True,
                    "autopush": True,
                },
            }
            if ctx.age_key.is_file():
                age_keygen = ctx.runner.which("age-keygen")
                if not age_keygen:
                    raise BootstrapAbort(
                        "age-keygen was not found on PATH; install the age "
                        "package and re-run peel bootstrap"
                    )
                result = ctx.runner.run(
                    [age_keygen, "-y", str(ctx.age_key)], capture=True
                )
                if result.returncode != 0 or not result.stdout.strip():
                    raise BootstrapAbort(
                        "Could not derive the age recipient from "
                        f"{ctx.age_key}: {result_detail(result)}"
                    )
                payload["encryption"] = "age"
                payload["age"] = {
                    "identity": str(ctx.age_key),
                    "recipient": result.stdout.strip().splitlines()[0].strip(),
                }
            write_json(config_path, payload)
            ctx.detail(f"Wrote chezmoi config at {config_path}")
    command = [
        chezmoi,
        "apply",
        "--keep-going",
        "--exclude=scripts",
        "--source",
        str(source),
        "--destination",
        str(ctx.home),
    ]
    result = ctx.runner.run(command)
    if result.returncode != 0:
        raise BootstrapAbort(
            f"chezmoi apply failed: {result_detail(result)}"
        )
    if ctx.options.dry_run:
        ctx.detail(f"Would apply dotfiles from {source}")
    else:
        ctx.detail(f"Applied dotfiles from {source}")
    resolve_peel_repo(ctx)


def stage_post_scripts(ctx: BootstrapContext) -> None:
    ctx.begin("Dotfiles post-apply scripts")
    if ctx.options.skip_post_scripts:
        ctx.skip("post-apply scripts disabled")
        return
    if ctx.options.skip_dotfiles:
        ctx.skip("dotfiles disabled")
        return
    source = ctx.source_dir or ctx.dotfiles_dir
    scripts_dir = source / ".chezmoiscripts"
    if not scripts_dir.is_dir():
        ctx.detail(f"No scripts directory at {scripts_dir}")
        if ctx.options.dry_run:
            sh = ctx.runner.which("sh") or "/bin/sh"
            env = os.environ.copy()
            env["CHEZMOI_SOURCE_DIR"] = str(source)
            for name in POST_APPLY_SCRIPTS:
                if name == POST_APPLY_SCRIPTS[0] and ctx.options.skip_peel:
                    ctx.detail(
                        f"Skipping {name} because peel install is disabled"
                    )
                    continue
                ctx.detail(f"Would run {name} from the checkout")
                ctx.runner.run([sh, str(scripts_dir / name)], env=env)
    else:
        sh = ctx.runner.which("sh") or "/bin/sh"
        for name in POST_APPLY_SCRIPTS:
            if name == POST_APPLY_SCRIPTS[0] and ctx.options.skip_peel:
                ctx.detail(
                    f"Skipping {name} because peel install is disabled "
                    "(it also installs non-Peel Python/Node/Rust tools)"
                )
                continue
            script = scripts_dir / name
            if not script.is_file():
                ctx.detail(f"Skipping missing script {name}")
                continue
            env = os.environ.copy()
            env["CHEZMOI_SOURCE_DIR"] = str(source)
            ctx.detail(f"Running {name}")
            result = ctx.runner.run([sh, str(script)], env=env)
            if result.returncode != 0:
                ctx.warn(f"{name} failed: {result_detail(result)}")
    fc_cache = ctx.runner.which("fc-cache")
    if not fc_cache and ctx.options.dry_run:
        fc_cache = "fc-cache"
    if fc_cache:
        ctx.detail(
            "Would refresh font cache"
            if ctx.options.dry_run
            else "Refreshing font cache"
        )
        result = ctx.runner.run([fc_cache, "-f"])
        if result.returncode != 0:
            ctx.warn(f"fc-cache failed: {result_detail(result)}")
    else:
        ctx.detail("fc-cache not found; skipping font cache refresh")


__all__ = [
    "POST_APPLY_SCRIPTS",
    "existing_chezmoi_config",
    "has_encrypted_files",
    "looks_like_dotfiles",
    "resolve_peel_repo",
    "stage_age_key",
    "stage_apply",
    "stage_dotfiles_source",
    "stage_post_scripts",
]
