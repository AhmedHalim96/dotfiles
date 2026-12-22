"""Peel dock user-service lifecycle."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time

import gen_config as gen

from ..common import run


DOCK_UNIT = "peel-dock.service"


def _dock_active(systemctl: str | None = None) -> bool:
    systemctl = systemctl or shutil.which("systemctl")
    if not systemctl:
        return False
    try:
        return (
            run([systemctl, "--user", "is-active", "--quiet", DOCK_UNIT], timeout=8)
            .returncode
            == 0
        )
    except subprocess.TimeoutExpired:
        return False


def _signal_dock_hup(systemctl: str | None = None) -> bool:
    systemctl = systemctl or shutil.which("systemctl")
    if not systemctl:
        return False
    try:
        result = run(
            [systemctl, "--user", "show", "-p", "MainPID", "--value", DOCK_UNIT],
            timeout=8,
        )
        pid_text = result.stdout.strip()
        if result.returncode == 0 and pid_text.isdigit() and int(pid_text) > 1:
            os.kill(int(pid_text), signal.SIGHUP)
            return True
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        result = run(
            [
                systemctl,
                "--user",
                "kill",
                "--signal=SIGHUP",
                "--kill-whom=main",
                DOCK_UNIT,
            ],
            timeout=8,
        )
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        return False


def reload_dock() -> bool:
    """Reload the running dock's config and palette with SIGHUP."""
    systemctl = shutil.which("systemctl")
    if not systemctl or not _dock_active(systemctl):
        return False
    if _signal_dock_hup(systemctl):
        time.sleep(0.15)
        if _dock_active(systemctl):
            return True
    try:
        result = run([systemctl, "--user", "restart", DOCK_UNIT], timeout=20)
    except subprocess.TimeoutExpired:
        return False
    if result.returncode != 0:
        return False
    time.sleep(0.15)
    return _dock_active(systemctl)


def apply_dock(dirs: gen.TargetDirs, enabled: bool) -> str:
    """Enable/start or disable/stop the Peel dock service."""
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return "saved"
    if enabled:
        if not (dirs.systemd_user / DOCK_UNIT).is_file():
            return "saved"
        try:
            run([systemctl, "--user", "daemon-reload"], timeout=15)
        except subprocess.TimeoutExpired:
            pass
        try:
            run([systemctl, "--user", "enable", DOCK_UNIT], timeout=15)
        except subprocess.TimeoutExpired:
            pass
        if _dock_active(systemctl):
            if _signal_dock_hup(systemctl):
                time.sleep(0.15)
                if _dock_active(systemctl):
                    return "live"
            try:
                run([systemctl, "--user", "restart", DOCK_UNIT], timeout=20)
            except subprocess.TimeoutExpired:
                pass
        else:
            try:
                run([systemctl, "--user", "start", DOCK_UNIT], timeout=20)
            except subprocess.TimeoutExpired:
                pass
        time.sleep(0.15)
        return "live" if _dock_active(systemctl) else "saved"
    try:
        run([systemctl, "--user", "disable", "--now", DOCK_UNIT], timeout=20)
    except subprocess.TimeoutExpired:
        pass
    try:
        run([systemctl, "--user", "stop", DOCK_UNIT], timeout=20)
    except subprocess.TimeoutExpired:
        pass
    return "removed" if not _dock_active(systemctl) else "saved"
