"""Root helper, systemd user units and login-shell stages."""

from __future__ import annotations

import os
import pwd
from pathlib import Path

from peelgen import notify_runtime
from peelgen.schema import TargetDirs

from ..context import BootstrapContext
from ..util import result_detail


def stage_root_helper(ctx: BootstrapContext) -> None:
    ctx.begin("Root helper (SDDM/Limine)")
    if ctx.options.skip_root_helper:
        ctx.skip("root helper disabled")
        return
    helper = ctx.peel_repo / "system/install-root-helper.sh"
    if not helper.is_file() and not ctx.options.dry_run:
        ctx.warn(f"Root helper installer not found at {helper}")
        return
    prefix: list[str] = []
    if ctx.euid != 0:
        if not ctx.runner.which("sudo"):
            ctx.warn("sudo was not found; skipping root helper")
            return
        prefix = ["sudo"]
    result = ctx.runner.run([*prefix, str(helper)])
    if result.returncode != 0:
        ctx.warn(f"Root helper install failed: {result_detail(result)}")
        return
    if ctx.options.dry_run:
        ctx.detail("Would install the root helper")
    else:
        ctx.detail("Root helper installed")


def unit_dir_has_swaync(user_dir: Path) -> bool:
    path = user_dir / notify_runtime.SWAYNC_UNIT
    return path.is_file() or path.is_symlink()


def desired_units(ctx: BootstrapContext) -> list[str]:
    settings = ctx.load_settings()
    runtime = str((settings.get("bar") or {}).get("runtime") or "eww")
    bar_unit = "peel-bar.service" if runtime == "gtk" else "eww-bar.service"
    user_dir = ctx.home / ".config/systemd/user"
    dry = ctx.options.dry_run

    def local_unit(name: str) -> bool:
        path = user_dir / name
        return dry or path.is_file() or (path.is_symlink() and path.exists())

    units: list[str] = []

    def add(name: str, condition: bool = True) -> None:
        if condition and name not in units:
            units.append(name)

    add("chezmoi-sync.timer", local_unit("chezmoi-sync.timer"))
    add(bar_unit, local_unit(bar_unit))
    dock = bool((settings.get("dock") or {}).get("enabled", False))
    backend = notify_runtime.backend_of(settings)
    if backend == notify_runtime.SWAYNC_BACKEND:
        dirs = TargetDirs(systemd_user=user_dir)
        swaync_available = (
            unit_dir_has_swaync(user_dir)
            or notify_runtime.unit_file_available(dirs, notify_runtime.SWAYNC_UNIT)
        )
        add(notify_runtime.SWAYNC_UNIT, dry or swaync_available)
    else:
        add(notify_runtime.GTK_UNIT, local_unit(notify_runtime.GTK_UNIT))
        add(
            notify_runtime.GTK_UI_UNIT,
            notify_runtime.ui_unit_required(settings)
            and local_unit(notify_runtime.GTK_UI_UNIT),
        )
    add("peel-dock.service", dock and local_unit("peel-dock.service"))
    launcher = ((settings.get("launcher") or {}).get("backend") or "fuzzel")
    add(
        "peel-launcher.service",
        launcher == "peel" and local_unit("peel-launcher.service"),
    )
    apps = settings.get("apps") or {}
    gtklock = bool((apps.get("gtklock") or {}).get("enabled", False))
    add("peel-lock.service", gtklock and local_unit("peel-lock.service"))
    wallpaper = bool(
        (settings.get("wallpaper") or {}).get("auto_sync", False)
    )
    add(
        "peel-wallpaper.path",
        wallpaper and local_unit("peel-wallpaper.path"),
    )
    add(
        "gallery-manager.service",
        local_unit("gallery-manager.service"),
    )
    add("timer-daemon.service", local_unit("timer-daemon.service"))
    return units


def stage_services(ctx: BootstrapContext) -> None:
    ctx.begin("User services")
    if ctx.options.skip_services:
        ctx.skip("service setup disabled")
        return
    systemctl = ctx.runner.which("systemctl")
    if not systemctl:
        ctx.warn("systemctl was not found; service units were not enabled")
        return
    units = desired_units(ctx)
    if not units:
        ctx.detail("No user units to enable")
        return
    has_user_session = True
    if not ctx.options.dry_run:
        check = ctx.runner.run(
            [systemctl, "--user", "show-environment"], capture=True
        )
        has_user_session = check.returncode == 0
    if not has_user_session:
        ctx.warn(
            "No systemd user session is available. After logging in run:\n"
            "  systemctl --user daemon-reload\n"
            "  systemctl --user enable "
            + " ".join(units)
        )
        return
    settings = ctx.load_settings()
    backend = notify_runtime.backend_of(settings)
    runtime = notify_runtime.runtime_of(settings)
    user_dir = ctx.home / ".config/systemd/user"
    swaync_link = user_dir / notify_runtime.SWAYNC_UNIT
    swaync_masked = False
    if swaync_link.is_symlink():
        try:
            swaync_masked = os.readlink(swaync_link) == "/dev/null"
        except OSError:
            swaync_masked = False
    if backend == notify_runtime.SWAYNC_BACKEND and swaync_masked:
        result = ctx.runner.run(
            [systemctl, "--user", "unmask", notify_runtime.SWAYNC_UNIT]
        )
        if result.returncode != 0:
            ctx.warn(
                f"Could not unmask {notify_runtime.SWAYNC_UNIT}: "
                f"{result_detail(result)}"
            )
    disable_names: list[str] = []
    if backend == notify_runtime.SWAYNC_BACKEND:
        disable_names.append(notify_runtime.GTK_UNIT)
    if not notify_runtime.overlay_required(runtime, backend):
        disable_names.append(notify_runtime.GTK_UI_UNIT)
    for name in disable_names:
        old_unit = user_dir / name
        if not old_unit.is_file():
            continue
        result = ctx.runner.run([systemctl, "--user", "disable", name])
        if result.returncode != 0:
            ctx.warn(
                f"Could not disable {name}: {result_detail(result)}"
            )
    reload_result = ctx.runner.run([systemctl, "--user", "daemon-reload"])
    if reload_result.returncode != 0:
        ctx.warn(
            f"systemctl --user daemon-reload failed: "
            f"{result_detail(reload_result)}"
        )
    for unit in units:
        result = ctx.runner.run([systemctl, "--user", "enable", unit])
        if result.returncode != 0:
            ctx.warn(f"Could not enable {unit}: {result_detail(result)}")
        elif ctx.options.dry_run:
            ctx.detail(f"Would enable {unit}")
        else:
            ctx.detail(f"Enabled {unit}")


def current_shell() -> str:
    try:
        return pwd.getpwuid(os.getuid()).pw_shell or ""
    except (KeyError, OSError):
        return os.environ.get("SHELL", "")


def stage_shell(ctx: BootstrapContext) -> None:
    ctx.begin("Login shell")
    if ctx.options.skip_shell:
        ctx.skip("login shell disabled")
        return
    zsh = ctx.runner.which("zsh")
    if not zsh and Path("/usr/bin/zsh").is_file():
        zsh = "/usr/bin/zsh"
    if not zsh:
        ctx.detail("zsh is not installed; leaving login shell unchanged")
        return
    if Path(current_shell()).name == "zsh":
        ctx.detail("Login shell is already zsh")
        return
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except (KeyError, OSError):
        user = os.environ.get("USER", "")
    if not user:
        ctx.warn("Could not determine the current user; not running chsh")
        return
    chsh = ctx.runner.which("chsh") or "chsh"
    prefix: list[str] = []
    if ctx.euid != 0:
        if not ctx.runner.which("sudo"):
            ctx.warn("sudo was not found; not changing login shell")
            return
        prefix = ["sudo"]
    result = ctx.runner.run([*prefix, chsh, "-s", zsh, user])
    if result.returncode != 0:
        ctx.warn(f"chsh failed: {result_detail(result)}")
        return
    if ctx.options.dry_run:
        ctx.detail(f"Would set login shell to {zsh}")
    else:
        ctx.detail(f"Login shell set to {zsh}")


__all__ = [
    "current_shell",
    "desired_units",
    "stage_root_helper",
    "stage_services",
    "stage_shell",
]
