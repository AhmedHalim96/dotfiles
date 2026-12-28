"""Dock item activation, window focusing and application launching mixin."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time

from gi.repository import Gio, GLib

try:  # GLib 2.80+ moved unix helpers to separate GIR modules.
    from gi.repository import GioUnix  # noqa: E402
except (ImportError, ValueError):
    GioUnix = None

from peelgen.common import DEFAULT_SETTINGS, atomic_write
from peelgen.dock_clients import (
    app_task_argv,
    client_action_function,
    update_dock_pins,
)
from peelgen.dock_entries import DesktopEntry, entry_match_keys, find_desktop_entry
from peelgen.generators.dock import dock_config
from peelgen.schema.sanitize import sanitize

from .config import CONFIG_PATH, log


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

    def launch_argv(self, argv: list[str]) -> None:
        """Launch an argv detached from the dock's service cgroup."""
        if not isinstance(argv, list) or not argv:
            return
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
                log(f"systemd-run scope failed for command: {exc}")
        try:
            subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as exc:
            log(f"command failed to start: {exc}")

    def launch_command(self, command: str) -> None:
        self.launch_argv(["/bin/sh", "-c", command])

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

    def desktop_id_for_client(self, client: dict) -> str | None:
        """Resolve a running client to its installed .desktop entry id."""
        appid = str(client.get("appid") or "").strip().casefold()
        if not appid:
            return None
        fallback = None
        for entry in (getattr(self, "entries", {}) or {}).values():
            if appid not in entry_match_keys(entry):
                continue
            id_key = entry.id.casefold()
            if id_key == appid or id_key == f"{appid}.desktop":
                return entry.id
            if fallback is None:
                fallback = entry.id
        return fallback

    def client_is_pinned(self, client: dict) -> bool:
        if not isinstance(client, dict):
            return False
        for item in self.dock.get("items") or []:
            if (
                isinstance(item, dict)
                and item.get("type") in ("app", "command")
                and self.client_matches_item(item, client)
            ):
                return True
        return False

    def toggle_client_pin(self, client_id: int) -> None:
        """Pin or unpin the client's app in the dock off the UI thread."""
        if not isinstance(client_id, int) or isinstance(client_id, bool):
            return
        threading.Thread(
            target=self.toggle_client_pin_worker,
            args=(client_id,),
            daemon=True,
        ).start()

    def toggle_client_pin_worker(self, client_id: int) -> None:
        client = self.clients.get(client_id)
        if not isinstance(client, dict):
            client = self.mmsg_json("get", "client", str(client_id))
        if not isinstance(client, dict) or not client.get("id"):
            return
        lock = getattr(self, "pin_lock", None)
        if lock is None:
            self._toggle_client_pin_sync(client)
            return
        with lock:
            self._toggle_client_pin_sync(client)

    def _toggle_client_pin_sync(self, client: dict) -> None:
        try:
            raw = json.loads(DEFAULT_SETTINGS.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log(f"could not read settings for pin: {exc}")
            return
        if not isinstance(raw, dict):
            log("could not pin window: settings.json is not an object")
            return
        dock = raw.get("dock")
        if not isinstance(dock, dict):
            dock = {}
            raw["dock"] = dock
        items = dock.get("items")
        if not isinstance(items, list):
            items = []
        currently_pinned = any(
            isinstance(item, dict)
            and item.get("type") in ("app", "command")
            and self.client_matches_item(item, client)
            for item in items
        )
        desktop_id = self.desktop_id_for_client(client)
        new_items, changed = update_dock_pins(
            items,
            client,
            desktop_id,
            matches_pin=self.client_matches_item,
            pin=not currently_pinned,
        )
        if not changed:
            return
        dock["items"] = new_items
        try:
            config_text = dock_config(sanitize(raw))
            atomic_write(DEFAULT_SETTINGS, json.dumps(raw, indent=2) + "\n")
            atomic_write(CONFIG_PATH, config_text)
        except OSError as exc:
            log(f"could not save dock pin: {exc}")
            return
        action = "pinned" if not currently_pinned else "unpinned"
        label = client.get("appid") or client.get("title") or client.get("id")
        log(f"{action} {label}")
        GLib.idle_add(self._reload_after_pin)

    def _reload_after_pin(self) -> bool:
        if getattr(self, "running", False):
            self.reload()
        return False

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

    @staticmethod
    def client_ids_argument(argument: str, fallback: int | None = None) -> list[int]:
        ids: list[int] = []
        for part in str(argument or "").split(","):
            try:
                number = int(part.strip())
            except (TypeError, ValueError):
                continue
            if number > 0 and number not in ids:
                ids.append(number)
        if not ids and isinstance(fallback, int) and not isinstance(fallback, bool):
            ids.append(fallback)
        return ids

    def client_action_worker(self, client_id: int, action: str, argument: str) -> None:
        if action in ("minimize-all", "restore-all", "close-all"):
            for target_id in self.client_ids_argument(argument, client_id):
                if action == "close-all":
                    self.mmsg_dispatch("killclient", target_id)
                    continue
                client = self.clients.get(target_id)
                if not isinstance(client, dict) or not client.get("id"):
                    client = self.mmsg_json("get", "client", str(target_id))
                if not isinstance(client, dict) or not client.get("id"):
                    continue
                if action == "minimize-all":
                    if not client.get("is_minimized"):
                        self.mmsg_dispatch("minimized", target_id)
                elif client.get("is_minimized"):
                    self.restore_or_focus_client(client)
            return
        client = self.mmsg_json("get", "client", str(client_id))
        if not isinstance(client, dict) or not client.get("id"):
            return
        if action == "pin":
            self.toggle_client_pin_worker(client_id)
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
        if action == "app-task":
            desktop_id = self.desktop_id_for_client(client)
            entry = self.entries.get(desktop_id) if desktop_id else None
            argv = app_task_argv(client, entry, argument)
            if argv:
                self.launch_argv(argv)
            return
        function = client_action_function(action)
        if function:
            self.mmsg_dispatch(function, client_id)
