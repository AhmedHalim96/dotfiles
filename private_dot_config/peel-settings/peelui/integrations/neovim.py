"""Applying the generated theme to running Neovim instances."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import gen_config as gen

from ..common import run


def neovim_servers() -> list[Path]:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    base = Path(runtime)
    if not base.is_dir():
        return []
    return sorted(path for path in base.glob("nvim.*") if path.is_socket())


def apply_neovim_theme(dirs: gen.TargetDirs) -> str:
    """Apply the colorscheme to listening Neovim instances; return live or saved."""
    colors = dirs.nvim / "colors/peel.lua"
    if not colors.is_file():
        return ""
    nvim = shutil.which("nvim")
    if not nvim:
        return ""

    applied = 0
    for server in neovim_servers():
        try:
            result = run(
                [
                    nvim,
                    "--server",
                    str(server),
                    "--remote-expr",
                    "execute('colorscheme peel')",
                ],
                timeout=6,
            )
        except subprocess.TimeoutExpired:
            continue
        if result.returncode == 0:
            applied += 1
    return "live" if applied else "saved"
