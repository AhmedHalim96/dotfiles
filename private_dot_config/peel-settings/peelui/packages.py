"""GTK-free package maintenance and management helpers.

The helpers inspect the pacman cache, orphaned packages, pinned versions,
available repo and AUR updates, the existing package prefetch service and
update-reminder timer, build safe argument lists for package-manager/systemd
commands (with pkexec for administrator rights) and clear AUR helper caches
under ``~/.cache/yay`` and ``~/.cache/paru``.  No shell is used for
package-manager commands, and every mutating action is explicit.
"""

from __future__ import annotations

import codecs
import json
import os
import re
import selectors
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .package_core import (
    ASKPASS_TITLE,
    ASKPASS_TOOLS,
    AUR_HELPERS,
    AUTO_UPDATE_DROPIN,
    AUTO_UPDATE_MODES,
    AUTO_UPDATE_MODE_LABELS,
    AUTO_UPDATE_MODE_SCRIPT,
    AUTO_UPDATE_SERVICE,
    AUTO_UPDATE_TIMER,
    ActionResult,
    AurCache,
    AutoUpdateStatus,
    CacheInfo,
    DEFAULT_PACKAGE_PREFS,
    DEFAULT_PACMAN_CACHE_DIR,
    DEFAULT_REMINDER_INTERVAL,
    IGNOREPKG_SCRIPT,
    PACMAN_CONF,
    PACMAN_KEEP_CHOICES,
    PackageInfo,
    PackageStatus,
    REMINDER_INTERVALS,
    REMINDER_SERVICE,
    REMINDER_TIMER,
    ReminderStatus,
    SUDO_AUTH_TIMEOUT,
    UpdateInfo,
    _ANSI_RE,
    _INSTALLED_MARKER_RE,
    _PACKAGE_NAME_RE,
    _SEARCH_HEADER_RE,
    _UPDATE_LINE_RE,
    _atomic_write_text,
    _normalize_package_names,
    _output_lines,
    _system_python,
    validate_package_name,
)
from .package_auth import (
    PrivilegeSession,
    askpass_environment,
    askpass_helper_path,
    askpass_helper_script,
    authenticate_sudo,
    ensure_askpass_helper,
    find_askpass_tool,
    find_askpass_tool_path,
    sudo_credentials_cached,
    summarize_sudo_auth_error,
)
from .package_inventory import (
    aur_cache_paths,
    clear_aur_caches,
    clear_cache_directory,
    directory_size,
    find_aur_helper_path,
    format_bytes,
    list_all_packages,
    list_aur_updates,
    list_orphans,
    list_updates,
    parse_ignorepkg,
    parse_package_search_output,
    parse_pacman_cache_dirs,
    parse_update_lines,
    read_pacman_cache_dirs,
    read_pinned_packages,
    search_aur_packages,
    search_packages,
    set_ignorepkg,
    set_ignorepkg_many,
)
from .package_runner import (
    format_command_for_progress,
    run_command,
    run_command_streaming,
    summarize_command_result,
)
from .package_reminders import (
    _atomic_write_text,
    collect_reminder_status,
    configure_reminder,
    format_update_reminder,
    read_package_prefs,
    reminder_config_path,
    reminder_service_text,
    reminder_timer_text,
    reminder_unit_paths,
    remove_reminder_units,
    write_package_prefs,
    write_reminder_units,
)


def build_paccache_command(
    keep: int,
    *,
    uninstalled: bool = False,
    paccache_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    if keep < 0 or (not uninstalled and keep < 1):
        raise ValueError("keep must be at least 1 unless removing uninstalled packages")
    program = paccache_path or "paccache"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-r"])
    if uninstalled:
        command.append("-u")
    command.extend(["-k", str(keep)])
    return command


def build_orphan_remove_command(
    orphans: list[str] | tuple[str, ...],
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    names = [str(name).strip() for name in orphans if str(name).strip()]
    if not names:
        raise ValueError("no orphaned packages to remove")
    invalid = [name for name in names if not _PACKAGE_NAME_RE.match(name)]
    if invalid:
        raise ValueError(
            "invalid package name(s): " + ", ".join(invalid[:5])
        )
    program = pacman_path or "pacman"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-Rns", "--noconfirm", *names])
    return command


def build_install_packages_command(
    packages: list[str] | tuple[str, ...] | str,
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    names = _normalize_package_names(packages)
    program = pacman_path or "pacman"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-S", "--needed", "--noconfirm", *names])
    return command


def build_install_package_command(
    package: str,
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    return build_install_packages_command(
        [package], pacman_path=pacman_path, pkexec_path=pkexec_path
    )


def build_uninstall_packages_command(
    packages: list[str] | tuple[str, ...] | str,
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    names = _normalize_package_names(packages)
    program = pacman_path or "pacman"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-Rns", "--noconfirm", *names])
    return command


def build_uninstall_package_command(
    package: str,
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    return build_uninstall_packages_command(
        [package], pacman_path=pacman_path, pkexec_path=pkexec_path
    )


def build_update_install_command(
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    program = pacman_path or "pacman"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-Su", "--noconfirm"])
    return command


def build_aur_update_install_command(
    *,
    helper_path: str | None = None,
) -> list[str]:
    """Build an AUR-only helper upgrade command run as the desktop user."""
    helper = helper_path or find_aur_helper_path()
    if not helper:
        raise RuntimeError("yay or paru was not found on PATH")
    return [
        helper,
        "-Sua",
        "--noconfirm",
        "--sudoloop",
        "--sudoflags=-A",
    ]


def build_aur_install_command(
    packages: list[str] | tuple[str, ...] | str,
    *,
    helper_path: str | None = None,
) -> list[str]:
    """Build an AUR helper install command run as the desktop user."""
    names = _normalize_package_names(packages)
    helper = helper_path or find_aur_helper_path()
    if not helper:
        raise RuntimeError("yay or paru was not found on PATH")
    return [
        helper,
        "-S",
        "--aur",
        "--needed",
        "--noconfirm",
        "--sudoloop",
        "--sudoflags=-A",
        *names,
    ]


def build_aur_command_with_sudo(
    command: list[str],
    *,
    sudo_path: str | None = None,
) -> list[str]:
    """Wrap an AUR helper command so its sudo calls reuse one timestamp.

    The wrapper authenticates with ``sudo -A -v`` and then execs the helper
    without changing the process ID, so sudo timestamps keyed by parent
    process are reused by the helper's internal sudo invocations.
    """
    if not command:
        raise ValueError("command is required")
    sudo = sudo_path or shutil.which("sudo")
    if not sudo:
        raise RuntimeError("sudo was not found on PATH")
    shell = shutil.which("sh") or "/bin/sh"
    script = f'{shlex.quote(sudo)} -A -v || exit $?; exec "$@"'
    return [shell, "-c", script, "peel-aur-helper", *command]


def build_pin_packages_command(
    packages: list[str] | tuple[str, ...] | str,
    pinned: bool,
    *,
    conf_path: Path | str = PACMAN_CONF,
    pkexec_path: str | None = None,
    python_path: str | None = None,
) -> list[str]:
    names = _normalize_package_names(packages)
    program = python_path or _system_python()
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(
        [
            "-I",
            "-c",
            IGNOREPKG_SCRIPT,
            str(conf_path),
            "add" if pinned else "remove",
            *names,
        ]
    )
    return command


def build_pin_command(
    package: str,
    pinned: bool,
    *,
    conf_path: Path | str = PACMAN_CONF,
    pkexec_path: str | None = None,
    python_path: str | None = None,
) -> list[str]:
    return build_pin_packages_command(
        [package],
        pinned,
        conf_path=conf_path,
        pkexec_path=pkexec_path,
        python_path=python_path,
    )


def build_auto_update_mode_command(
    mode: str,
    *,
    dropin_path: Path | str = AUTO_UPDATE_DROPIN,
    pkexec_path: str | None = None,
    python_path: str | None = None,
    systemctl_path: str | None = None,
) -> list[str]:
    if mode not in AUTO_UPDATE_MODES:
        raise ValueError(f"invalid auto-update mode: {mode!r}")
    program = python_path or _system_python()
    systemctl = systemctl_path or "/usr/bin/systemctl"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(
        [
            "-I",
            "-c",
            AUTO_UPDATE_MODE_SCRIPT,
            str(dropin_path),
            mode,
            systemctl,
        ]
    )
    return command


def build_auto_update_schedule_command(
    enabled: bool,
    *,
    pkexec_path: str | None = None,
    systemctl_path: str | None = None,
) -> list[str]:
    program = systemctl_path or "systemctl"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["enable" if enabled else "disable", "--now", AUTO_UPDATE_TIMER])
    return command


def build_auto_update_run_command(
    *,
    pkexec_path: str | None = None,
    systemctl_path: str | None = None,
) -> list[str]:
    program = systemctl_path or "systemctl"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["start", AUTO_UPDATE_SERVICE])
    return command


def format_systemd_time(value: str) -> str:
    text = " ".join(str(value or "").split())
    if not text or text in ("n/a", "0"):
        return ""
    match = re.match(
        r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+"
        r"(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}):\d{2}\s*(.*)$",
        text,
    )
    if match:
        suffix = f" {match.group(3)}" if match.group(3) else ""
        return f"{match.group(1)} {match.group(2)}{suffix}"
    match = re.match(
        r"^(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)min\s*)?"
        r"(?:(\d+(?:\.\d+)?)s)?$",
        text,
    )
    if match and any(match.groups()):
        days, hours, minutes, seconds = match.groups()
        parts = []
        if days:
            parts.append(f"{days}d")
        if hours:
            parts.append(f"{hours}h")
        if minutes:
            parts.append(f"{minutes}min")
        if not parts and seconds:
            parts.append(f"{int(float(seconds))}s")
        return "in " + " ".join(parts)
    return text


def _systemctl_show(
    systemctl: str, unit: str, *, user: bool = False
) -> dict[str, str]:
    command = [systemctl]
    if user:
        command.append("--user")
    command.extend(
        [
            "show",
            unit,
            "-p",
            "LoadState",
            "-p",
            "ActiveState",
            "-p",
            "UnitFileState",
            "-p",
            "NextElapseUSecRealtime",
            "-p",
            "NextElapseUSecMonotonic",
            "-p",
            "LastTriggerUSec",
            "-p",
            "ExecStart",
            "-p",
            "Result",
            "-p",
            "ExecMainStatus",
        ]
    )
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            detail or f"systemctl show {unit} exited with status {result.returncode}"
        )
    props: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        props[key.strip()] = value.strip()
    return props


def collect_auto_update_status(
    systemctl_path: str | None = None,
    *,
    dropin_path: Path | str = AUTO_UPDATE_DROPIN,
) -> AutoUpdateStatus:
    systemctl = (
        shutil.which("systemctl")
        if systemctl_path is None
        else (systemctl_path or None)
    )
    if not systemctl:
        return AutoUpdateStatus(
            False,
            AUTO_UPDATE_TIMER,
            AUTO_UPDATE_SERVICE,
            False,
            False,
            False,
            "unknown",
            "",
            "",
            "",
            "systemctl was not found on PATH",
        )
    try:
        timer = _systemctl_show(systemctl, AUTO_UPDATE_TIMER)
        service = _systemctl_show(systemctl, AUTO_UPDATE_SERVICE)
    except Exception as exc:  # noqa: BLE001 - reported in the UI
        return AutoUpdateStatus(
            False,
            AUTO_UPDATE_TIMER,
            AUTO_UPDATE_SERVICE,
            False,
            False,
            False,
            "unknown",
            "",
            "",
            "",
            str(exc),
        )
    available = (
        timer.get("LoadState", "not-found") != "not-found"
        or service.get("LoadState", "not-found") != "not-found"
    )
    if not available:
        return AutoUpdateStatus(
            False,
            AUTO_UPDATE_TIMER,
            AUTO_UPDATE_SERVICE,
            False,
            False,
            False,
            "unknown",
            "",
            "",
            "",
            f"{AUTO_UPDATE_TIMER} was not found",
        )

    dropin = Path(dropin_path)
    mode = "custom"
    try:
        dropin_text = dropin.read_text(encoding="utf-8")
    except OSError:
        dropin_text = ""
    if dropin_text:
        if "-Syuw" in dropin_text:
            mode = "download"
        elif "-Syu" in dropin_text:
            mode = "install"
    if mode == "custom":
        exec_start = service.get("ExecStart", "")
        if "-Syuw" in exec_start:
            mode = "download"
        elif "-Syu" in exec_start:
            mode = "install"

    last_run = format_systemd_time(timer.get("LastTriggerUSec", ""))
    next_run = format_systemd_time(
        timer.get("NextElapseUSecRealtime", "")
        or timer.get("NextElapseUSecMonotonic", "")
    )
    result_state = service.get("Result", "")
    main_status = service.get("ExecMainStatus", "")
    detail = ""
    if result_state and result_state not in ("success",):
        detail = f"last run: {result_state}"
    elif main_status and main_status not in ("0", ""):
        detail = f"last run exit {main_status}"
    return AutoUpdateStatus(
        True,
        AUTO_UPDATE_TIMER,
        AUTO_UPDATE_SERVICE,
        timer.get("ActiveState") == "active",
        timer.get("UnitFileState") == "enabled",
        service.get("ActiveState") == "active",
        mode,
        last_run,
        next_run,
        detail,
        "",
    )


def collect_status(
    *,
    conf_path: Path | str = PACMAN_CONF,
    home: Path | str | None = None,
    pacman_path: str | None = None,
    paccache_path: str | None = None,
    pkexec_path: str | None = None,
    systemctl_path: str | None = None,
    dropin_path: Path | str = AUTO_UPDATE_DROPIN,
    sudo_path: str | None = None,
    askpass_tool: str | None = None,
    aur_helper_path: str | None = None,
) -> PackageStatus:
    pacman = (
        shutil.which("pacman") if pacman_path is None else (pacman_path or None)
    )
    paccache = (
        shutil.which("paccache")
        if paccache_path is None
        else (paccache_path or None)
    )
    pkexec = (
        shutil.which("pkexec") if pkexec_path is None else (pkexec_path or None)
    )
    systemctl = (
        shutil.which("systemctl")
        if systemctl_path is None
        else (systemctl_path or None)
    )
    sudo = (
        shutil.which("sudo") if sudo_path is None else (sudo_path or None)
    )
    askpass = (
        find_askpass_tool_path()
        if askpass_tool is None
        else (askpass_tool or None)
    )
    aur_helper = (
        find_aur_helper_path()
        if aur_helper_path is None
        else (aur_helper_path or None)
    )

    cache_dirs: list[CacheInfo] = []
    for path in read_pacman_cache_dirs(conf_path):
        exists = path.is_dir() and not path.is_symlink()
        size, files = directory_size(path) if exists else (0, 0)
        cache_dirs.append(CacheInfo(path, exists, size, files))

    if pacman:
        try:
            orphans = tuple(list_orphans(pacman))
            orphans_error = ""
        except Exception as exc:  # noqa: BLE001 - reported in the UI
            orphans = ()
            orphans_error = str(exc)
        try:
            updates = tuple(list_updates(pacman))
            updates_error = ""
        except Exception as exc:  # noqa: BLE001 - reported in the UI
            updates = ()
            updates_error = str(exc)
    else:
        orphans = ()
        orphans_error = "pacman was not found on PATH"
        updates = ()
        updates_error = "pacman was not found on PATH"

    if aur_helper:
        try:
            aur_updates = tuple(list_aur_updates(aur_helper))
            aur_updates_error = ""
        except Exception as exc:  # noqa: BLE001 - reported in the UI
            aur_updates = ()
            aur_updates_error = str(exc)
    else:
        aur_updates = ()
        aur_updates_error = "yay or paru was not found on PATH"

    try:
        pinned = tuple(read_pinned_packages(conf_path))
        pinned_error = ""
    except Exception as exc:  # noqa: BLE001 - reported in the UI
        pinned = ()
        pinned_error = str(exc)

    aur_caches = tuple(
        AurCache(helper, path, *directory_size(path))
        for helper, path in aur_cache_paths(home)
    )
    auto_update = collect_auto_update_status(
        systemctl, dropin_path=dropin_path
    )
    reminder = collect_reminder_status(home, systemctl)
    return PackageStatus(
        pacman=pacman,
        paccache=paccache,
        pkexec=pkexec,
        cache_dirs=tuple(cache_dirs),
        orphans=orphans,
        orphans_error=orphans_error,
        aur_caches=aur_caches,
        pinned=pinned,
        pinned_error=pinned_error,
        updates=updates,
        updates_error=updates_error,
        aur_helper=aur_helper,
        aur_updates=aur_updates,
        aur_updates_error=aur_updates_error,
        auto_update=auto_update,
        reminder=reminder,
        systemctl=systemctl,
        python3=_system_python(),
        sudo=sudo,
        askpass_tool=askpass,
    )
