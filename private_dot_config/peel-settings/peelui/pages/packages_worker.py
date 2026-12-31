"""Packages page background action worker and completion."""

from __future__ import annotations

import threading
from pathlib import Path
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from .. import packages as packages_mod  # noqa: E402
from .packages_shared import (  # noqa: E402
    PACKAGE_CONTEXT_ACTIONS,
    PACKAGE_FILTER_LABELS,
    PACKAGE_FILTER_MODES,
    PACKAGE_PROGRESS_ACTION_KINDS,
    PackageRow,
)

class PackagesWorkerMixin:
    def _start_package_action(self, kind: str, label: str, payload: dict):
        if self._packages_action_running:
            self.toast("A package action is already running")
            return
        self._packages_action_running = True
        show_progress = kind in PACKAGE_PROGRESS_ACTION_KINDS
        payload = dict(payload)
        status = self._packages_status
        if status is not None:
            payload.setdefault("pkexec", status.pkexec)
            payload.setdefault("sudo", status.sudo)
            payload.setdefault("askpass_tool", status.askpass_tool)
        self.packages_summary_row.set_title(f"{label}…")
        if show_progress:
            subtitle = "See the progress window for live output"
        elif kind == "sudo_authenticate":
            subtitle = "Waiting for the administrator password prompt"
        else:
            subtitle = "Waiting for the package operation to finish"
        self.packages_summary_row.set_subtitle(subtitle)
        self._update_package_controls()
        if show_progress:
            self._open_package_progress_dialog(label)
        self.toast(f"{label}…")
        threading.Thread(
            target=self._packages_action_worker,
            args=(kind, payload, show_progress),
            daemon=True,
        ).start()

    def _packages_action_worker(
        self, kind: str, payload: dict, show_progress: bool = False
    ):
        ok = False
        message = ""

        def on_output(line: str):
            if show_progress:
                GLib.idle_add(self._append_package_progress, line)

        def run_package_command(
            command: list[str],
            timeout: float = 600.0,
            *,
            cwd: Path | str | None = None,
            env: dict[str, str] | None = None,
            privileged: bool = True,
        ):
            if privileged:
                session = packages_mod.PrivilegeSession(
                    sudo_path=payload.get("sudo"),
                    pkexec_path=payload.get("pkexec"),
                    askpass_tool=payload.get("askpass_tool"),
                )
                auth = session.ensure_authenticated(
                    on_output=on_output if show_progress else None
                )
                if not auth.ok:
                    return auth
                command = session.command(command)
            if show_progress:
                on_output(
                    "$ " + packages_mod.format_command_for_progress(command)
                )
            kwargs: dict = {"timeout": timeout}
            if cwd is not None:
                kwargs["cwd"] = cwd
            if env is not None:
                kwargs["env"] = env
            if show_progress:
                kwargs["on_output"] = on_output
            return packages_mod.run_command(command, **kwargs)

        def run_aur_command(
            command: list[str],
            timeout: float = 1800.0,
        ):
            env = packages_mod.askpass_environment(
                payload.get("askpass_tool")
            )
            if env is None:
                return packages_mod.ActionResult(
                    False, 127, "No graphical password prompt is available"
                )
            sudo = payload.get("sudo")
            if not sudo:
                return packages_mod.ActionResult(
                    False, 127, "sudo was not found on PATH"
                )
            try:
                wrapped = packages_mod.build_aur_command_with_sudo(
                    command, sudo_path=sudo
                )
            except (OSError, ValueError, RuntimeError) as exc:
                return packages_mod.ActionResult(False, 127, str(exc))
            return run_package_command(
                wrapped,
                timeout=timeout,
                env=env,
                privileged=False,
            )

        try:
            if kind == "sudo_authenticate":
                session = packages_mod.PrivilegeSession(
                    sudo_path=payload.get("sudo"),
                    pkexec_path=payload.get("pkexec"),
                    askpass_tool=payload.get("askpass_tool"),
                )
                result = session.ensure_authenticated()
                ok = result.ok
                if ok:
                    message = (
                        "Administrator session authenticated"
                        if session.sudo_available
                        else "pkexec will be used for administrator authentication"
                    )
                else:
                    message = result.message
            elif kind == "paccache_old":
                command = packages_mod.build_paccache_command(
                    int(payload["keep"]),
                    paccache_path=payload["paccache"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command)
                ok, message = result.ok, result.message
            elif kind == "paccache_uninstalled":
                command = packages_mod.build_paccache_command(
                    0,
                    uninstalled=True,
                    paccache_path=payload["paccache"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command)
                ok, message = result.ok, result.message
            elif kind == "remove_orphans":
                orphans = list(payload["orphans"])
                command = packages_mod.build_orphan_remove_command(
                    orphans,
                    pacman_path=payload["pacman"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command, timeout=900.0)
                ok = result.ok
                if ok:
                    count = len(orphans)
                    message = (
                        f"Removed {count} orphaned package"
                        f"{'s' if count != 1 else ''}"
                    )
                else:
                    message = result.message
            elif kind == "aur_cache":
                freed, errors = packages_mod.clear_aur_caches(
                    [payload["path"]]
                )
                if errors:
                    ok = False
                    message = "Could not remove all cache files: " + "; ".join(
                        errors[:3]
                    )
                else:
                    ok = True
                    message = (
                        f"Cleared AUR cache "
                        f"({packages_mod.format_bytes(freed)})"
                    )
            elif kind in ("install_package", "install_packages"):
                names = payload.get("names")
                if names is None:
                    names = [payload["name"]]
                command = packages_mod.build_install_packages_command(
                    names,
                    pacman_path=payload["pacman"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command, timeout=1800.0)
                ok = result.ok
                if ok:
                    count = len(names)
                    message = (
                        f"Installed {names[0]}"
                        if count == 1
                        else f"Installed {count} packages"
                    )
                else:
                    message = result.message
            elif kind == "install_aur_packages":
                names = list(payload["names"])
                command = packages_mod.build_aur_install_command(
                    names,
                    helper_path=payload["helper"],
                )
                result = run_aur_command(command, timeout=1800.0)
                ok = result.ok
                if ok:
                    message = (
                        f"Installed {names[0]}"
                        if len(names) == 1
                        else f"Installed {len(names)} AUR packages"
                    )
                else:
                    message = result.message
            elif kind == "install_mixed_packages":
                repo_names = list(payload.get("repo_names") or [])
                aur_names = list(payload.get("aur_names") or [])
                total = len(repo_names) + len(aur_names)
                result = packages_mod.ActionResult(True, 0, "")
                if repo_names:
                    command = packages_mod.build_install_packages_command(
                        repo_names,
                        pacman_path=payload["pacman"],
                        pkexec_path=payload["pkexec"],
                    )
                    result = run_package_command(
                        command, timeout=1800.0
                    )
                if result.ok and aur_names:
                    command = packages_mod.build_aur_install_command(
                        aur_names,
                        helper_path=payload["helper"],
                    )
                    result = run_aur_command(command, timeout=1800.0)
                ok = result.ok
                if ok:
                    message = (
                        f"Installed {total} packages"
                        if total != 1
                        else f"Installed {repo_names[0] if repo_names else aur_names[0]}"
                    )
                else:
                    message = result.message
            elif kind in ("uninstall_package", "uninstall_packages"):
                names = payload.get("names")
                if names is None:
                    names = [payload["name"]]
                command = packages_mod.build_uninstall_packages_command(
                    names,
                    pacman_path=payload["pacman"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command, timeout=900.0)
                ok = result.ok
                if ok:
                    count = len(names)
                    message = (
                        f"Uninstalled {names[0]}"
                        if count == 1
                        else f"Uninstalled {count} packages"
                    )
                else:
                    message = result.message
            elif kind in ("pin_package", "pin_packages"):
                names = payload.get("names")
                if names is None:
                    names = [payload["name"]]
                command = packages_mod.build_pin_packages_command(
                    names,
                    payload["pinned"],
                    conf_path=payload["conf"],
                    pkexec_path=payload["pkexec"],
                    python_path=payload["python"],
                )
                result = run_package_command(command, timeout=60.0)
                ok, message = result.ok, result.message
            elif kind == "auto_update_mode":
                command = packages_mod.build_auto_update_mode_command(
                    payload["mode"],
                    pkexec_path=payload["pkexec"],
                    python_path=payload["python"],
                    systemctl_path=payload["systemctl"],
                )
                result = run_package_command(command, timeout=60.0)
                ok, message = result.ok, result.message
            elif kind == "auto_update_schedule":
                command = packages_mod.build_auto_update_schedule_command(
                    bool(payload["enabled"]),
                    pkexec_path=payload["pkexec"],
                    systemctl_path=payload["systemctl"],
                )
                result = run_package_command(command, timeout=60.0)
                ok = result.ok
                if ok:
                    message = (
                        "Scheduled updates enabled"
                        if payload["enabled"]
                        else "Scheduled updates disabled"
                    )
                else:
                    message = result.message
            elif kind == "run_auto_update":
                command = packages_mod.build_auto_update_run_command(
                    pkexec_path=payload["pkexec"],
                    systemctl_path=payload["systemctl"],
                )
                result = run_package_command(command, timeout=3600.0)
                ok = result.ok
                message = (
                    "Scheduled package update finished"
                    if ok
                    else result.message
                )
            elif kind == "install_updates":
                command = packages_mod.build_update_install_command(
                    pacman_path=payload["pacman"],
                    pkexec_path=payload["pkexec"],
                )
                result = run_package_command(command, timeout=3600.0)
                ok = result.ok
                if ok:
                    count = int(payload.get("count", 0))
                    message = (
                        f"Installed {count} update"
                        f"{'s' if count != 1 else ''}"
                    )
                else:
                    message = result.message
            elif kind == "install_aur_updates":
                command = packages_mod.build_aur_update_install_command(
                    helper_path=payload["helper"],
                )
                result = run_aur_command(command, timeout=3600.0)
                ok = result.ok
                if ok:
                    count = int(payload.get("count", 0))
                    message = (
                        f"Updated {count} AUR package"
                        f"{'s' if count != 1 else ''}"
                    )
                else:
                    message = result.message
            elif kind == "reminder_configure":
                result = packages_mod.configure_reminder(
                    payload.get("home"),
                    enabled=bool(payload["enabled"]),
                    interval_hours=int(payload["interval"]),
                    systemctl_path=payload.get("systemctl") or None,
                )
                ok, message = result.ok, result.message
            elif kind == "reminder_test":
                result = run_package_command(
                    [
                        payload["python"],
                        "-m",
                        "peel.update_reminder",
                        "--force",
                    ],
                    timeout=60.0,
                    cwd=payload["repo"],
                    privileged=False,
                )
                ok = result.ok
                message = (
                    "Update reminder notification sent"
                    if ok
                    else result.message
                )
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            ok = False
            message = str(exc)
        if not ok and message and message != "Authentication cancelled":
            message = f"Action failed: {message}"
        if show_progress:
            progress_message = message or (
                "Package action completed" if ok else "Package action failed"
            )
            GLib.idle_add(
                self._finish_package_progress, ok, progress_message
            )
        GLib.idle_add(
            self._packages_action_done, ok, message, kind, payload
        )

    def _packages_action_done(
        self,
        ok: bool,
        message: str,
        kind: str = "",
        payload: dict | None = None,
    ):
        self._packages_action_running = False
        if not message:
            message = (
                "Package action completed" if ok else "Package action failed"
            )
        self.toast(message)
        self.refresh_package_status()
        if kind in (
            "install_package",
            "install_packages",
            "install_aur_packages",
            "install_mixed_packages",
            "uninstall_package",
            "uninstall_packages",
            "install_updates",
            "install_aur_updates",
        ):
            self.load_package_catalog()
        return False
