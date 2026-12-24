"""Dock item activation, window focusing and application launching mixin."""

from __future__ import annotations

import shutil
import subprocess
import threading
import time

from gi.repository import Gio, GLib

try:  # GLib 2.80+ moved unix helpers to separate GIR modules.
    from gi.repository import GioUnix  # noqa: E402
except (ImportError, ValueError):
    GioUnix = None

from peelgen.dock_clients import client_action_function
from peelgen.dock_entries import DesktopEntry, find_desktop_entry

from .config import log


class ActionsMixin:
    def activate_item(self, index: int) -> None:
        items = self.dock["items"]
        if index < 0 or index >= len(items):
            return
        self.activate_spec(dict(items[index]), self.item_matches.get(index, []))

    def activate_spec(self, item: dict, matches: list[dict] | None = None) -> None:
        if not isinstance(item, dict):
            return
        matches = list(matches or [])
        kind = item.get("type")
        if kind == "client":
            windows = [
                window
                for window in (item.get("windows") or [])
                if isinstance(window, dict)
            ]
            if len(windows) > 1:
                client_id = windows[0].get("client_id")
                if isinstance(client_id, int):
                    self.focus_client_by_id(client_id)
                return
            client_id = item.get("client_id")
            if isinstance(client_id, int):
                self.toggle_minimize_client(client_id)
            return
        if kind == "separator":
            return
        if kind == "app":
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
        elif kind == "command":
            if matches:
                client_id = matches[0].get("id")
                if isinstance(client_id, int):
                    self.focus_client_by_id(client_id)
                    return
            command = item.get("command") or ""
            if command:
                self.launch_command(command)

    def focus_client_by_id(self, client_id: int) -> None:
        """Focus/restore a window off the UI thread."""
        if not isinstance(client_id, int) or isinstance(client_id, bool):
            return
        threading.Thread(
            target=self.focus_client_by_id_worker,
            args=(client_id,),
            daemon=True,
        ).start()

    def focus_client_by_id_worker(self, client_id: int) -> None:
        client = self.clients.get(client_id)
        if not isinstance(client, dict) or not client.get("id"):
            client = self.mmsg_json("get", "client", str(client_id))
        if not isinstance(client, dict) or not client.get("id"):
            return
        self.restore_or_focus_client(client)

    def restore_or_focus_client(self, client: dict) -> None:
        """Focus a client, restoring minimized windows without flattening tile state."""
        client_id = client.get("id")
        if not isinstance(client_id, int):
            return
        if not client.get("is_minimized"):
            self.mmsg_dispatch("focusid", client_id)
            return
        was_floating = bool(client.get("is_floating"))
        self.mmsg_dispatch("focusid", client_id)
        if was_floating:
            # focusid restores through the scratchpad; clear that flag while
            # keeping the window floating.
            self.mmsg_dispatch("toggleglobal", client_id)
        else:
            # focusid brought it back as a floating scratchpad; put it back
            # into tiled layout (which also clears the scratchpad flag).
            time.sleep(0.05)
            self.mmsg_dispatch("togglefloating", client_id)

    def focus_client_worker(self, client_id: int, desktop_id: str) -> None:
        client = self.mmsg_json("get", "client", str(client_id))
        if not isinstance(client, dict) or not client.get("id"):
            # The window disappeared between the click and the dispatch; bring
            # the application back instead of doing nothing.
            entry = self.entries.get(desktop_id)
            if entry is not None:
                GLib.idle_add(self.launch_entry_idle, entry)
            return
        self.restore_or_focus_client(client)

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

    def toggle_minimize_client(self, client_id: int) -> None:
        """Toggle a client's minimized state from a primary dock click."""
        if not isinstance(client_id, int):
            return
        threading.Thread(
            target=self.toggle_minimize_client_worker,
            args=(client_id,),
            daemon=True,
        ).start()

    def toggle_minimize_client_worker(self, client_id: int) -> None:
        client = self.mmsg_json("get", "client", str(client_id))
        if not isinstance(client, dict) or not client.get("id"):
            return
        if client.get("is_minimized"):
            self.restore_or_focus_client(client)
        else:
            self.mmsg_dispatch("minimized", client_id)

    def close_client_middle(self, client_id: int) -> None:
        """Middle-click closes a client (focus first, like the eww widget)."""
        if not isinstance(client_id, int):
            return
        threading.Thread(
            target=self.close_client_middle_worker,
            args=(client_id,),
            daemon=True,
        ).start()

    def close_client_middle_worker(self, client_id: int) -> None:
        client = self.mmsg_json("get", "client", str(client_id))
        if not isinstance(client, dict) or not client.get("id"):
            return
        self.mmsg_dispatch("focusid", client_id)
        self.mmsg_dispatch("killclient", client_id)

    def perform_client_action(
        self, client_id: int, action: str, argument: str = ""
    ) -> None:
        """Run a context-menu action off the UI thread."""
        if not isinstance(client_id, int):
            return
        threading.Thread(
            target=self.client_action_worker,
            args=(client_id, str(action or ""), str(argument or "")),
            daemon=True,
        ).start()

    def client_action_worker(self, client_id: int, action: str, argument: str) -> None:
        client = self.mmsg_json("get", "client", str(client_id))
        if not isinstance(client, dict) or not client.get("id"):
            return
        if action == "copy":
            title = str(client.get("title") or "")
            wl_copy = shutil.which("wl-copy")
            if not wl_copy:
                return
            try:
                subprocess.run(
                    [wl_copy],
                    input=title,
                    text=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
            return
        if action == "tag":
            try:
                tag = int(argument)
            except (TypeError, ValueError):
                return
            if (client.get("tags") or []) == [tag]:
                return
            # focusid selects the client's monitor, so the tag change and view
            # switch happen on the monitor that actually owns the client.
            self.mmsg_dispatch("focusid", client_id)
            self.mmsg_dispatch(f"tag,{tag},0", client_id)
            return
        if action == "monitor":
            if not argument or argument == client.get("monitor"):
                return
            self.mmsg_dispatch(f"tagmon,{argument}", client_id)
            return
        if action == "minimize":
            if client.get("is_minimized"):
                self.restore_or_focus_client(client)
            else:
                self.mmsg_dispatch("minimized", client_id)
            return
        function = client_action_function(action)
        if function:
            self.mmsg_dispatch(function, client_id)
