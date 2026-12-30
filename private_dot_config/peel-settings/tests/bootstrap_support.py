"""Shared fakes and fixture writers for bootstrap tests."""

from __future__ import annotations

import json
import shlex
from pathlib import Path

from peel.bootstrap import CommandFailed, CommandResult, CommandRunner
from peel.bootstrap.stages.dotfiles import POST_APPLY_SCRIPTS


class FakeRunner(CommandRunner):
    """Record commands and return scripted results without touching the system."""

    def __init__(
        self,
        *,
        dry_run: bool = False,
        out=None,
        err=None,
        tools: set[str] | None = None,
        responder=None,
        fail: set[str] | None = None,
    ):
        super().__init__(dry_run=dry_run, out=out, err=err)
        self.tools = set(tools or ())
        self.responder = responder
        self.fail = set(fail or ())
        self.commands: list[dict] = []

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}" if name in self.tools else None

    def run(self, argv, *, capture=False, check=False, env=None, cwd=None):
        command = [str(part) for part in argv]
        self.commands.append(
            {"argv": command, "capture": capture, "env": env, "cwd": cwd}
        )
        if self.dry_run:
            print(f"[dry-run] {shlex.join(command)}", file=self.out)
            return CommandResult(command, 0, "", "")
        if command and command[0] in self.fail:
            result = CommandResult(command, 1, "", f"{command[0]} failed")
            if check:
                raise CommandFailed(result)
            return result
        if self.responder is not None:
            result = self.responder(command)
            if result is not None:
                if check and result.returncode != 0:
                    raise CommandFailed(result)
                return result
        return CommandResult(command, 0, "", "")

    def global_commands(self) -> list[list[str]]:
        return [entry["argv"] for entry in self.commands]


def _write_os_release(path: Path, distro_id: str, name: str) -> Path:
    path.write_text(
        f'ID={distro_id}\nNAME="{name}"\nPRETTY_NAME="{name}"\n',
        encoding="utf-8",
    )
    return path


def _write_package_manifests(source: Path) -> None:
    packages = source / ".repo/packages"
    packages.mkdir(parents=True, exist_ok=True)
    (packages / "native.txt").write_text(
        "\n".join(
            [
                "git",
                "neovim",
                "python-gobject",
                "github-cli",
                "wl-clipboard",
                "wf-recorder",
                "eww",
                "",
            ]
        ),
        encoding="utf-8",
    )
    (packages / "foreign.txt").write_text(
        "\n".join(
            [
                "yay-bin",
                "eww",
                "mangowm",
                "sddm-astronaut-theme",
                "",
            ]
        ),
        encoding="utf-8",
    )


def _write_post_scripts(source: Path) -> None:
    scripts = source / ".chezmoiscripts"
    scripts.mkdir(parents=True, exist_ok=True)
    for name in POST_APPLY_SCRIPTS:
        (scripts / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")


def _minimal_settings(runtime: str = "eww") -> dict:
    return {
        "bar": {"runtime": runtime},
        "dock": {"enabled": True},
        "wallpaper": {"auto_sync": True},
        "apps": {
            "gtklock": {"enabled": True},
            "sddm": {"enabled": True},
            "limine": {"enabled": True},
        },
    }


def _write_live_repo(home: Path, *, runtime: str = "eww") -> Path:
    repo = home / ".config/peel-settings"
    for path in (
        repo / "gen_config.py",
        repo / "setup.py",
        repo / "completions/_peel",
        repo / "system/install-root-helper.sh",
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    icon_root = repo / "peelui/assets/hicolor"
    for size in ("48x48", "512x512"):
        icon = icon_root / size / "apps/dev.ahmed.PeelSettings.png"
        icon.parent.mkdir(parents=True, exist_ok=True)
        icon.write_bytes(b"\x89PNG\r\n\x1a\n")
    (repo / "settings.json").write_text(
        json.dumps(_minimal_settings(runtime), indent=2) + "\n",
        encoding="utf-8",
    )
    return repo


def _write_user_units(home: Path) -> None:
    units = home / ".config/systemd/user"
    units.mkdir(parents=True, exist_ok=True)
    for name in (
        "chezmoi-sync.timer",
        "eww-bar.service",
        "peel-bar.service",
        "peel-dock.service",
        "peel-lock.service",
        "peel-notify.service",
        "peel-notify-ui.service",
        "peel-launcher.service",
        "peel-wallpaper.path",
        "gallery-manager.service",
        "timer-daemon.service",
    ):
        (units / name).write_text("[Unit]\n", encoding="utf-8")


__all__ = [
    "FakeRunner",
    "_minimal_settings",
    "_write_live_repo",
    "_write_os_release",
    "_write_package_manifests",
    "_write_post_scripts",
    "_write_user_units",
]
