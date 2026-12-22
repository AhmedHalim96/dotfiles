"""Session application helpers: reloads, running checks and lock bridge."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import gen_config as gen

from ..common import process_running, run


def reload_mango() -> bool:
    mmsg = shutil.which("mmsg")
    if not mmsg:
        return False
    try:
        result = run([mmsg, "dispatch", "reload_config"], timeout=10)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0




def restart_strata() -> bool:
    if not process_running("strata"):
        return False
    strata = shutil.which("strata")
    if not strata:
        return False
    try:
        run(["pkill", "-x", "strata"], timeout=6)
        for _ in range(30):
            if not process_running("strata"):
                break
            time.sleep(0.1)
        subprocess.Popen(
            [strata, "--gapplication-service"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def reload_swaync() -> bool:
    client = shutil.which("swaync-client")
    if not client or not process_running("swaync"):
        return False
    ok = True
    for flag in ("--reload-css", "--reload-config"):
        try:
            result = run([client, flag], timeout=8)
        except subprocess.TimeoutExpired:
            ok = False
            continue
        ok = ok and result.returncode == 0
    return ok


def floorp_running() -> bool:
    return process_running("floorp")


def copyq_running() -> bool:
    return process_running("copyq")


def neovim_running() -> bool:
    return process_running("nvim")


def system_sync_installed() -> bool:
    """Whether the one-time root helper and its path unit are installed."""
    helper = Path("/usr/local/lib/peel-settings/peel-system-sync")
    unit = Path("/etc/systemd/system/peel-system-sync.path")
    return helper.is_file() and unit.is_file()


def system_sync_status() -> dict:
    """Read the helper's last-run report, if it has run yet."""
    status = Path("/var/lib/peel-settings/system-sync.json")
    try:
        data = json.loads(status.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def apply_gtklock(dirs: gen.TargetDirs, enabled: bool) -> str:
    """Enable/disable the logind lock bridge; return a short status."""
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return ""
    unit = dirs.systemd_user / "peel-lock.service"
    if enabled:
        if not unit.is_file():
            return ""
        run([systemctl, "--user", "daemon-reload"], timeout=15)
        result = run(
            [systemctl, "--user", "enable", "--now", "peel-lock.service"], timeout=20
        )
        if result.returncode != 0:
            return ""
        run([systemctl, "--user", "restart", "peel-lock.service"], timeout=20)
        return "live"

    run([systemctl, "--user", "disable", "--now", "peel-lock.service"], timeout=20)
    run([systemctl, "--user", "stop", "peel-lock.service"], timeout=20)
    run([systemctl, "--user", "daemon-reload"], timeout=15)
    return "removed"
