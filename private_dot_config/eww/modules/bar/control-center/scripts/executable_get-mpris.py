#!/usr/bin/env python3
"""Publish the active MPRIS media player as JSON for the control center."""

import asyncio
import json
import os
import signal
import sys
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
        self.pinned_player = None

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

    def _candidates(self) -> list[tuple[int, str, dict]]:
        candidates = []
        for name, props in self.players.items():
            status = str(props.get("PlaybackStatus") or "Stopped")
            meta = props.get("Metadata") or {}
            title = first_text(str(meta.get("xesam:title") or ""))
            if not title or status == "Stopped":
                continue
            if status == "Playing":
                rank = 0
            elif status == "Paused":
                rank = 1
            else:
                continue

            artists = meta.get("xesam:artist") or []
            if isinstance(artists, str):
                artists = [artists]
            artist = first_text(", ".join(str(a) for a in artists if a))

            candidates.append(
                (
                    rank,
                    name,
                    {
                        "visible": True,
                        "status": status.lower(),
                        "title": title,
                        "artist": artist,
                        "album": first_text(str(meta.get("xesam:album") or "")),
                        "art": art_to_path(meta.get("mpris:artUrl")),
                        "player": name[len(MPRIS_PREFIX):],
                    },
                )
            )
        candidates.sort(key=lambda item: (item[0], item[1]))
        return candidates

    def _selected_index(self, candidates: list[tuple[int, str, dict]]) -> int:
        if self.pinned_player:
            for index, (_, name, _) in enumerate(candidates):
                if name == self.pinned_player:
                    return index
            # Pinned player stopped or disappeared; fall back to the default.
            self.pinned_player = None
        return 0

    def _build_state(self) -> dict:
        candidates = self._candidates()
        if not candidates:
            self.pinned_player = None
            return dict(EMPTY_STATE)
        index = self._selected_index(candidates)
        state = dict(candidates[index][2])
        state["index"] = index + 1
        state["count"] = len(candidates)
        state["dots"] = [
            {"index": i, "number": i + 1, "active": i == index}
            for i in range(len(candidates))
        ]
        return state

    def _emit(self):
        state = self._build_state()
        if state != self.last_state:
            print(json.dumps(state), flush=True)
            self.last_state = state

    def _select(self, index: int):
        candidates = self._candidates()
        if 0 <= index < len(candidates):
            self.pinned_player = candidates[index][1]
            self._emit()

    async def _refresh(self):
        names = await self._list_players()
        for stale in [name for name in self.players if name not in names]:
            del self.players[stale]
            if self.pinned_player == stale:
                self.pinned_player = None
        for name in names:
            try:
                props = await self._get_player(name)
            except Exception:
                props = None
            if props is None:
                self.players.pop(name, None)
                if self.pinned_player == name:
                    self.pinned_player = None
            else:
                self.players[name] = props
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
        await self._refresh()
        asyncio.create_task(self._worker())
        await asyncio.Future()


if __name__ == "__main__":
    try:
        asyncio.run(MprisMonitor().run())
    except KeyboardInterrupt:
        sys.exit(0)
