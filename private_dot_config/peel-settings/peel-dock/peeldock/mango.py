"""Mango IPC queries, watcher threads and client/monitor state mixin."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading

from gi.repository import Gdk, GLib

from peelgen.dock_entries import entry_match_keys, executable_basename

from .config import log


class MangoMixin:
    def mmsg_json(self, *args, timeout: float = 5.0):
        mmsg = shutil.which("mmsg")
        if not mmsg:
            return None
        try:
            result = subprocess.run(
                [mmsg, *args], capture_output=True, text=True, timeout=timeout
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0:
            return None
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            return None

    def mmsg_dispatch(self, function: str, client_id: int) -> bool:
        mmsg = shutil.which("mmsg")
        if not mmsg:
            return False
        try:
            result = subprocess.run(
                [mmsg, "dispatch", function, f"client,{client_id}"],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0

    def initial_state(self) -> None:
        if not shutil.which("mmsg"):
            return
        monitors = self.mmsg_json("get", "all-monitors")
        if monitors:
            self.store_monitors(monitors, refresh=False)
        clients = self.mmsg_json("get", "all-clients")
        if clients:
            self.store_clients(clients)
        focus = self.mmsg_json("get", "focusing-client")
        if focus:
            self.store_focus(focus, refresh=False)

    def start_watchers(self) -> None:
        if not shutil.which("mmsg"):
            return
        for args, handler in (
            (("watch", "all-clients"), self.store_clients),
            (("watch", "focusing-client"), self.store_focus),
            (("watch", "all-monitors"), self.store_monitors),
        ):
            thread = threading.Thread(
                target=self.watch_loop, args=(args, handler), daemon=True
            )
            thread.start()
            self.watcher_threads.append(thread)

    def watch_loop(self, args: tuple[str, ...], handler) -> None:
        while not self.stop_event.is_set():
            proc = None
            try:
                proc = subprocess.Popen(
                    ["mmsg", *args],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                )
                with self.watcher_lock:
                    self.watcher_procs.append(proc)
                assert proc.stdout is not None
                for line in proc.stdout:
                    if self.stop_event.is_set():
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if self.stop_event.is_set():
                        break
                    GLib.idle_add(self.dispatch_stream, handler, payload)
            except FileNotFoundError:
                if not self.logged_missing_mmsg:
                    log("mmsg was not found; running indicators are unavailable")
                    self.logged_missing_mmsg = True
                self.stop_event.wait(5.0)
            except Exception as exc:  # noqa: BLE001 - watchers retry forever
                if not self.stop_event.is_set():
                    log(f"{' '.join(args)} watcher stopped: {exc}")
            finally:
                if proc is not None:
                    with self.watcher_lock:
                        if proc in self.watcher_procs:
                            self.watcher_procs.remove(proc)
                    if proc.poll() is None:
                        try:
                            proc.terminate()
                            proc.wait(timeout=1)
                        except Exception:
                            proc.kill()
            if not self.stop_event.is_set():
                self.stop_event.wait(1.0)

    def dispatch_stream(self, handler, payload) -> bool:
        if self.running:
            try:
                handler(payload)
            except Exception as exc:  # noqa: BLE001 - never kill the GLib loop
                log(f"stream update failed: {exc}")
        return False

    # ------------------------------------------------------------------
    # Mango client / monitor state
    # ------------------------------------------------------------------

    def store_clients(self, payload, refresh: bool = True) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("clients"), list):
            return
        clients: dict[int, dict] = {}
        for client in payload["clients"]:
            if isinstance(client, dict) and isinstance(client.get("id"), int):
                clients[client["id"]] = client
        self.clients = clients
        self.mru = [client_id for client_id in self.mru if client_id in clients]
        self.rebuild_matches()
        if refresh and self.ready:
            self.queue_draw()

    def store_focus(self, payload, refresh: bool = True) -> None:
        if not isinstance(payload, dict):
            return
        client_id = payload.get("id")
        if isinstance(client_id, int):
            self.mru = [client_id] + [item for item in self.mru if item != client_id][:127]
        monitor = payload.get("monitor")
        monitor = monitor if isinstance(monitor, str) and monitor else None
        if monitor != self.focused_monitor:
            self.focused_monitor = monitor
            if refresh:
                self.schedule_monitor_check()
        self.rebuild_matches()
        if refresh and self.ready:
            self.queue_draw()

    def store_monitors(self, payload, refresh: bool = True) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("monitors"), list):
            return
        monitors: dict[str, dict] = {}
        active = None
        for monitor in payload["monitors"]:
            if not isinstance(monitor, dict):
                continue
            name = monitor.get("name")
            if not isinstance(name, str) or not name:
                continue
            monitors[name] = monitor
            if monitor.get("active"):
                active = name
        signature = tuple(
            sorted(
                (
                    name,
                    monitor.get("active"),
                    monitor.get("x"),
                    monitor.get("y"),
                    monitor.get("width"),
                    monitor.get("height"),
                    monitor.get("scale"),
                )
                for name, monitor in monitors.items()
            )
        )
        changed = signature != self.monitor_signature
        self.monitors = monitors
        self.active_monitor = active
        self.monitor_signature = signature
        if changed and refresh:
            self.schedule_monitor_check()

    def rebuild_matches(self) -> None:
        mru_rank = {client_id: index for index, client_id in enumerate(self.mru)}
        matches: dict[int, list[dict]] = {}
        for index, item in enumerate(self.dock["items"]):
            kind = item.get("type")
            found: list[dict] = []
            if kind == "app":
                entry = self.entries.get(item.get("id", ""))
                keys = (
                    entry_match_keys(entry)
                    if entry is not None
                    else {str(item.get("id", "")).removesuffix(".desktop").casefold()}
                )
                for client in self.clients.values():
                    appid = str(client.get("appid") or "").casefold()
                    if appid and appid in keys:
                        found.append(client)
            elif kind == "command":
                executable = executable_basename(str(item.get("command") or "")).casefold()
                if executable:
                    for client in self.clients.values():
                        if str(client.get("appid") or "").casefold() == executable:
                            found.append(client)
            if found:
                found.sort(
                    key=lambda client: (
                        mru_rank.get(client.get("id", -1), 10**9),
                        -int(client.get("id", 0)),
                    )
                )
                matches[index] = found
        self.item_matches = matches

    # ------------------------------------------------------------------
    # Monitor resolution
    # ------------------------------------------------------------------

    def schedule_monitor_check(self) -> None:
        if not self.ready or not self.running or self.monitor_check_id is not None:
            return
        self.monitor_check_id = GLib.idle_add(self.monitor_check)

    def monitor_check(self) -> bool:
        self.monitor_check_id = None
        if not self.running or not self.ready:
            return False
        self.sync_panels()
        return False

    def monitor_entries(self) -> list[tuple[object, str | None, int]]:
        """Pair each GDK monitor with its Mango IPC output name (if known)."""
        if self.display is None:
            self.display = Gdk.Display.get_default()
        if self.display is None:
            return []
        count = self.display.get_n_monitors()
        gdk_monitors = [self.display.get_monitor(index) for index in range(count)]
        entries: list[tuple[object, str | None, int]] = []
        used: set[str] = set()
        for index, monitor in enumerate(gdk_monitors):
            geometry = monitor.get_geometry()
            match = None
            for name, source in self.monitors.items():
                if name in used or not isinstance(source, dict):
                    continue
                try:
                    want = (
                        int(source.get("x", 0)),
                        int(source.get("y", 0)),
                        int(source.get("width", 0)),
                        int(source.get("height", 0)),
                    )
                except (TypeError, ValueError):
                    continue
                if (
                    geometry.x,
                    geometry.y,
                    geometry.width,
                    geometry.height,
                ) == want:
                    match = name
                    break
            if match is None:
                for name, source in self.monitors.items():
                    if name in used or not isinstance(source, dict):
                        continue
                    try:
                        want = (
                            int(source.get("width", 0)),
                            int(source.get("height", 0)),
                        )
                    except (TypeError, ValueError):
                        continue
                    if (geometry.width, geometry.height) == want:
                        match = name
                        break
            if match is not None:
                used.add(match)
            entries.append((monitor, match, index))
        return entries

    def resolve_monitors(self) -> list[tuple[object, tuple]]:
        """Return (Gdk.Monitor, panel key) pairs for the current dock mode."""
        entries = self.monitor_entries()
        if not entries:
            return []
        mode = str(self.dock.get("monitor") or "auto")
        if mode == "all":
            selected = entries
        else:
            target = None
            if mode != "auto":
                target = mode
            elif self.focused_monitor and self.focused_monitor in self.monitors:
                target = self.focused_monitor
            elif self.active_monitor and self.active_monitor in self.monitors:
                target = self.active_monitor
            else:
                for name, source in self.monitors.items():
                    if isinstance(source, dict) and source.get("active"):
                        target = name
                        break

            chosen = None
            if target:
                chosen = next((item for item in entries if item[1] == target), None)
                source = self.monitors.get(target)
                if chosen is None and isinstance(source, dict):
                    try:
                        want = (
                            int(source.get("x", 0)),
                            int(source.get("y", 0)),
                            int(source.get("width", 0)),
                            int(source.get("height", 0)),
                        )
                    except (TypeError, ValueError):
                        want = None
                    if want is not None:
                        for item in entries:
                            geometry = item[0].get_geometry()
                            if (
                                geometry.x,
                                geometry.y,
                                geometry.width,
                                geometry.height,
                            ) == want:
                                chosen = item
                                break
                        if chosen is None:
                            for item in entries:
                                geometry = item[0].get_geometry()
                                if (geometry.width, geometry.height) == (
                                    want[2],
                                    want[3],
                                ):
                                    chosen = item
                                    break
            if chosen is None:
                primary = self.display.get_primary_monitor() if self.display else None
                chosen = next(
                    (item for item in entries if item[0] is primary), entries[0]
                )
            selected = [chosen]

        resolved: list[tuple[object, tuple]] = []
        for monitor, name, _index in selected:
            geometry = monitor.get_geometry()
            label = name or "gdk"
            key = (
                label,
                geometry.x,
                geometry.y,
                geometry.width,
                geometry.height,
            )
            resolved.append((monitor, key))
        return resolved
