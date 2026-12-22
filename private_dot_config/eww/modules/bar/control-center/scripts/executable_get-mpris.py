#!/usr/bin/env python3
"""Publish the active MPRIS media player as JSON for the control center."""

import asyncio
import json
import os
import signal
import sys
import time
import typing
import urllib.parse

# Compatibility polyfill for Python 3.15+ (fixes dbus-next missing no_type_check_decorator)
if not hasattr(typing, "no_type_check_decorator"):
    def no_type_check_decorator(decorator):
        return decorator
    typing.no_type_check_decorator = no_type_check_decorator

from dbus_next.aio import MessageBus
from dbus_next.constants import BusType
from dbus_next.message import Message, MessageType

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
PLAYER_PATH = "/org/mpris/MediaPlayer2"
# playerctld mirrors the active player; ignore it so tracks are not listed twice.
IGNORED_PLAYERS = {"org.mpris.MediaPlayer2.playerctld"}
# Dot clicks select a player with SIGRTMIN + index.
MAX_SELECTABLE_PLAYERS = 16
# Persist the user's selected player across control-center openings.
STATE_DIR = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
SELECTION_FILE = os.path.join(STATE_DIR, "eww", "mpris-player")
# Bridge brief Stopped/empty-metadata transitions (track changes) before
# hiding a player or resetting the card.
STOP_GRACE = 0.8
EMIT_DEBOUNCE = 0.18

EMPTY_STATE = {
    "visible": False,
    "status": "stopped",
    "title": "",
    "artist": "",
    "album": "",
    "art": "",
    "player": "",
    "index": 0,
    "count": 0,
    "dots": [],
}


def unwrap(value):
    """Recursively unwrap DBus variants into native Python values."""
    if hasattr(value, "value"):
        return unwrap(value.value)
    if isinstance(value, dict):
        return {unwrap(k): unwrap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unwrap(v) for v in value]
    return value


def art_to_path(url) -> str:
    """Convert a file:// MPRIS art URL into a local path if it exists."""
    if not isinstance(url, str) or not url.startswith("file://"):
        return ""
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path)
    return path if os.path.isfile(path) else ""


def first_text(value: str) -> str:
    return " ".join(value.split())


class MprisMonitor:
    def __init__(self):
        self.bus = None
        self.players = {}
        self.last_state = None
        self.queue = asyncio.Queue()
        # Set only after the switcher is used; None means "first playing".
        self.pinned_player = self._load_pinned()
        # Last complete metadata per player, used to bridge partial updates.
        self.last_good = {}
        self.stop_since = {}
        self.emit_handle = None
        self.expiry_handle = None

    def _load_pinned(self):
        try:
            with open(SELECTION_FILE, encoding="utf-8") as state_file:
                name = state_file.read().strip()
        except OSError:
            return None
        if name.startswith(MPRIS_PREFIX) and name not in IGNORED_PLAYERS:
            return name
        return None

    def _save_pinned(self):
        try:
            if self.pinned_player:
                os.makedirs(os.path.dirname(SELECTION_FILE), exist_ok=True)
                with open(SELECTION_FILE, "w", encoding="utf-8") as state_file:
                    state_file.write(self.pinned_player + "\n")
            else:
                try:
                    os.unlink(SELECTION_FILE)
                except FileNotFoundError:
                    pass
        except OSError:
            pass

    def _set_pinned(self, name):
        if name == self.pinned_player:
            return
        self.pinned_player = name
        self._save_pinned()

    async def _call(self, message: Message):
        reply = await self.bus.call(message)
        if reply and reply.message_type == MessageType.METHOD_RETURN:
            return reply.body
        return None

    async def _list_players(self) -> list[str]:
        body = await self._call(
            Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="ListNames",
            )
        )
        if not body:
            return []
        names = unwrap(body[0]) or []
        return sorted(
            name
            for name in names
            if name.startswith(MPRIS_PREFIX) and name not in IGNORED_PLAYERS
        )

    async def _get_player(self, name: str):
        body = await self._call(
            Message(
                destination=name,
                path=PLAYER_PATH,
                interface="org.freedesktop.DBus.Properties",
                member="GetAll",
                signature="s",
                body=[PLAYER_IFACE],
            )
        )
        if not body:
            return None
        return unwrap(body[0]) or {}

    def _candidates(self) -> list[tuple[str, dict]]:
        now = time.monotonic()
        candidates = []
        for name, props in self.players.items():
            status = str(props.get("PlaybackStatus") or "Stopped")
            if status not in ("Playing", "Paused", "Stopped"):
                continue
            meta = props.get("Metadata") or {}
            title = first_text(str(meta.get("xesam:title") or ""))

            if status == "Stopped":
                # Players often report Stopped while switching tracks. Keep the
                # previous snapshot for a short grace period, then drop it.
                if name in self.last_good:
                    since = self.stop_since.setdefault(name, now)
                    if now - since < STOP_GRACE:
                        candidates.append((name, dict(self.last_good[name])))
                continue

            self.stop_since.pop(name, None)
            if title:
                artists = meta.get("xesam:artist") or []
                if isinstance(artists, str):
                    artists = [artists]
                base = {
                    "visible": True,
                    "status": status.lower(),
                    "title": title,
                    "artist": first_text(", ".join(str(a) for a in artists if a)),
                    "album": first_text(str(meta.get("xesam:album") or "")),
                    "art": art_to_path(meta.get("mpris:artUrl")),
                    "player": name[len(MPRIS_PREFIX):],
                }
                self.last_good[name] = base
            elif name in self.last_good:
                # Bridge transient metadata updates (track change, etc.) so
                # the card does not flash or switch players while reloading.
                base = dict(self.last_good[name])
                base["status"] = status.lower()
            else:
                continue

            candidates.append((name, dict(base)))

        # Keep dot order stable; selection ranking is applied separately.
        candidates.sort(key=lambda item: item[0])
        return candidates

    def _selected_index(self, candidates: list[tuple[str, dict]]) -> int:
        if self.pinned_player:
            for index, (name, _) in enumerate(candidates):
                if name == self.pinned_player:
                    return index
        for wanted in ("playing", "paused"):
            for index, (_, payload) in enumerate(candidates):
                if payload.get("status") == wanted:
                    return index
        return 0

    def _build_state(self) -> dict:
        candidates = self._candidates()
        if self.pinned_player and not any(
            name == self.pinned_player for name, _ in candidates
        ):
            props = self.players.get(self.pinned_player)
            status = str((props or {}).get("PlaybackStatus") or "Stopped")
            if props is None:
                self._set_pinned(None)
            elif status == "Stopped":
                since = self.stop_since.get(self.pinned_player)
                if since is None or time.monotonic() - since >= STOP_GRACE:
                    self._set_pinned(None)
        if not candidates:
            return dict(EMPTY_STATE)
        index = self._selected_index(candidates)
        state = dict(candidates[index][1])
        state["index"] = index + 1
        state["count"] = len(candidates)
        state["dots"] = [
            {"index": i, "number": i + 1} for i in range(len(candidates))
        ]
        return state

    def _schedule_expiry(self):
        if self.expiry_handle is not None:
            self.expiry_handle.cancel()
            self.expiry_handle = None
        now = time.monotonic()
        earliest = None
        for name, since in list(self.stop_since.items()):
            props = self.players.get(name)
            if props is None or name not in self.last_good:
                self.stop_since.pop(name, None)
                continue
            if str(props.get("PlaybackStatus") or "") != "Stopped":
                self.stop_since.pop(name, None)
                continue
            remaining = STOP_GRACE - (now - since)
            if remaining > 0 and (earliest is None or remaining < earliest):
                earliest = remaining
        if earliest is not None:
            self.expiry_handle = asyncio.get_running_loop().call_later(
                earliest + 0.02, self._emit
            )

    def _emit(self):
        if self.emit_handle is not None:
            self.emit_handle.cancel()
            self.emit_handle = None
        state = self._build_state()
        if state != self.last_state:
            print(json.dumps(state), flush=True)
            self.last_state = state
        self._schedule_expiry()

    def _schedule_emit(self):
        if self.emit_handle is not None:
            self.emit_handle.cancel()
        self.emit_handle = asyncio.get_running_loop().call_later(
            EMIT_DEBOUNCE, self._emit
        )

    def _select(self, index: int):
        candidates = self._candidates()
        if 0 <= index < len(candidates):
            self._set_pinned(candidates[index][0])
            self._emit()

    async def _refresh(self, debounce: bool = True):
        names = await self._list_players()
        for stale in [name for name in self.players if name not in names]:
            del self.players[stale]
            self.last_good.pop(stale, None)
            self.stop_since.pop(stale, None)
            if self.pinned_player == stale:
                self._set_pinned(None)
        for name in names:
            try:
                props = await self._get_player(name)
            except Exception:
                props = None
            if props is None:
                # Keep the previous snapshot; the player may be mid-transition
                # or shutting down, and NameOwnerChanged will clean it up.
                continue
            self.players[name] = props
        if debounce:
            self._schedule_emit()
        else:
            self._emit()

    async def _worker(self):
        while True:
            await self.queue.get()
            # Collapse bursts of signals into a single refresh.
            while not self.queue.empty():
                self.queue.get_nowait()
            try:
                await self._refresh()
            except Exception as err:
                sys.stderr.write(f"[get-mpris] refresh error: {err}\n")
                sys.stderr.flush()

    def _schedule(self):
        self.queue.put_nowait(None)

    def _handle_message(self, msg: Message):
        if msg.message_type != MessageType.SIGNAL:
            return
        try:
            if (
                msg.interface == "org.freedesktop.DBus.Properties"
                and msg.member == "PropertiesChanged"
                and msg.path == PLAYER_PATH
            ):
                body = unwrap(msg.body) or []
                if body and body[0] == PLAYER_IFACE:
                    changed = body[1] if len(body) > 1 and isinstance(body[1], dict) else {}
                    invalidated = (
                        body[2] if len(body) > 2 and isinstance(body[2], list) else []
                    )
                    keys = set(changed) | set(invalidated)
                    if keys & {"PlaybackStatus", "Metadata"}:
                        self._schedule()
            elif (
                msg.interface == "org.freedesktop.DBus"
                and msg.member == "NameOwnerChanged"
            ):
                body = unwrap(msg.body) or []
                if body and str(body[0]).startswith(MPRIS_PREFIX):
                    self._schedule()
        except Exception as err:
            sys.stderr.write(f"[get-mpris] signal error: {err}\n")
            sys.stderr.flush()

    async def run(self):
        self.bus = await MessageBus(bus_type=BusType.SESSION).connect()
        for rule in (
            "type='signal',interface='org.freedesktop.DBus.Properties',"
            "member='PropertiesChanged',path='/org/mpris/MediaPlayer2'",
            "type='signal',interface='org.freedesktop.DBus',"
            "member='NameOwnerChanged',arg0namespace='org.mpris.MediaPlayer2'",
        ):
            await self._call(
                Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="AddMatch",
                    signature="s",
                    body=[rule],
                )
            )
        self.bus.add_message_handler(self._handle_message)
        loop = asyncio.get_running_loop()
        for index in range(MAX_SELECTABLE_PLAYERS):
            loop.add_signal_handler(int(signal.SIGRTMIN) + index, self._select, index)
        await self._refresh(debounce=False)
        asyncio.create_task(self._worker())
        await asyncio.Future()


if __name__ == "__main__":
    try:
        asyncio.run(MprisMonitor().run())
    except KeyboardInterrupt:
        sys.exit(0)
