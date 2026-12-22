"""Dock item activation, window focusing and application launching mixin."""

from __future__ import annotations

import shutil
import subprocess
import threading

from gi.repository import Gio, GLib

try:  # GLib 2.80+ moved unix helpers to separate GIR modules.
    from gi.repository import GioUnix  # noqa: E402
except (ImportError, ValueError):
    GioUnix = None

from peelgen.dock_entries import DesktopEntry, find_desktop_entry

from .config import log


class ActionsMixin:
    def activate_item(self, index: int) -> None:
        if index < 0 or index >= len(self.dock["items"]):
            return
        item = dict(self.dock["items"][index])
        if item.get("type") == "separator":
            return
        matches = list(self.item_matches.get(index, []))
        if item.get("type") == "app":
            if matches:
                client_id = matches[0].get("id")
                if isinstance(client_id, int):
                    threading.Thread(
                        target=self.focus_client_worker,
                        args=(client_id, item.get("id", "")),
                        daemon=True,
                    ).start()
                    return
            entry = self.entries.get(item.get("id", "")) or find_desktop_entry(
                item.get("id", ""), self.entries
            )
            if entry is None:
                log(f"desktop entry not found: {item.get('id')}")
                return
            self.launch_entry(entry)
        elif item.get("type") == "command":
            command = item.get("command") or ""
            if command:
                self.launch_command(command)

    def focus_client_worker(self, client_id: int, desktop_id: str) -> None:
        client = self.mmsg_json("get", "client", str(client_id))
        if not isinstance(client, dict) or not client.get("id"):
            # The window disappeared between the click and the dispatch; bring
            # the application back instead of doing nothing.
            entry = self.entries.get(desktop_id)
            if entry is not None:
                GLib.idle_add(self.launch_entry_idle, entry)
            return
        # Mango's focusid uses client_active(), which restores a minimized
        # window, switches to its tag and focuses it without changing whether
        # it is tiled, floating or global.
        self.mmsg_dispatch("focusid", client_id)

    def launch_entry_idle(self, entry: DesktopEntry) -> bool:
        if self.running:
            self.launch_entry(entry)
        return False

    def spawn_in_scope(self, command: list[str]) -> bool:
        """Run a quick launcher in its own transient user scope.

        Desktop apps must not stay in peel-dock.service's cgroup, otherwise
        stopping or restarting the dock would take the launched apps down
        with it. systemd-run --scope moves the launcher (and the app it
        spawns) to an independent transient scope under the user manager.
        """
        runner = shutil.which("systemd-run")
        if not runner:
            return False
        try:
            result = subprocess.run(
                [
                    runner,
                    "--user",
                    "--scope",
                    "--quiet",
                    "--collect",
                    "--",
                    *command,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0

    def launch_command(self, command: str) -> None:
        argv = ["/bin/sh", "-c", command]
        runner = shutil.which("systemd-run")
        if runner:
            try:
                subprocess.Popen(
                    [
                        runner,
                        "--user",
                        "--scope",
                        "--quiet",
                        "--collect",
                        "--",
                        *argv,
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return
            except OSError as exc:
                log(f"systemd-run scope failed for custom command: {exc}")
        try:
            subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as exc:
            log(f"custom command failed to start: {exc}")

    def launch_entry(self, entry: DesktopEntry) -> None:
        gio = shutil.which("gio")
        if gio and self.spawn_in_scope([gio, "launch", str(entry.path)]):
            return
        gtk_launch = shutil.which("gtk-launch")
        if gtk_launch and self.spawn_in_scope([gtk_launch, entry.id]):
            return
        app_info_cls = (
            GioUnix.DesktopAppInfo
            if GioUnix is not None and hasattr(GioUnix, "DesktopAppInfo")
            else Gio.DesktopAppInfo
        )
        try:
            info = app_info_cls.new_from_filename(str(entry.path))
            if info is not None:
                info.launch([], None)
                return
        except Exception as exc:  # noqa: BLE001 - fall back to gtk-launch
            log(f"GIO launch failed for {entry.id}: {exc}")
        if gtk_launch:
            try:
                subprocess.Popen(
                    [gtk_launch, entry.id],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return
            except OSError as exc:
                log(f"gtk-launch failed for {entry.id}: {exc}")
        log(f"could not launch {entry.id}")
