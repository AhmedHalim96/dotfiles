"""Event-driven MPRIS watcher backed by the session D-Bus.

The old control-center implementation polls ``playerctl`` every few seconds.
This watcher mirrors the eww monitor instead: it listens for MPRIS
``PropertiesChanged`` / ``Seeked`` / ``NameOwnerChanged`` signals, emits a
debounced snapshot, and refreshes the playback position once per second while
a player is playing.  ``dbus-next`` is imported lazily so the module remains
importable (and falls back to polling) when the dependency is unavailable.
"""

from __future__ import annotations

import asyncio
import copy
import threading
import time

from .common import empty_mpris
from .constants import ART_FAILURE_TTL, IGNORED_PLAYERS
from .mpris import art_to_path, format_track_time, player_icon, player_label

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
PLAYER_PATH = "/org/mpris/MediaPlayer2"
STOP_GRACE = 0.8
EMIT_DEBOUNCE = 0.18
POSITION_INTERVAL = 1.0


def unwrap(value):
    """Recursively unwrap D-Bus variants into native Python values."""
    if hasattr(value, "value"):
        return unwrap(value.value)
    if isinstance(value, dict):
        return {unwrap(key): unwrap(item) for key, item in value.items()}
    if isinstance(value, list):
        return [unwrap(item) for item in value]
    return value


def first_text(value: str) -> str:
    return " ".join(value.split())


def _short_player(name: str) -> str:
    return name[len(MPRIS_PREFIX) :] if name.startswith(MPRIS_PREFIX) else name


def _full_player(name: str | None) -> str | None:
    if not name:
        return None
    if name.startswith(MPRIS_PREFIX):
        return name
    return MPRIS_PREFIX + name


class MprisWatcher:
    """Background D-Bus listener that publishes the active MPRIS snapshot."""

    def __init__(self, callback, selected_player: str | None = None, on_failure=None):
        self.callback = callback
        self.on_failure = on_failure
        self.failed = False
        self._selected_player = str(selected_player or "").strip() or None
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._stop_requested = False
        self._started = False

        self._message_cls = None
        self._message_type = None
        self.bus = None
        self.players: dict[str, dict] = {}
        self.last_good: dict[str, dict] = {}
        self.stop_since: dict[str, float] = {}
        self.last_state: dict | None = None
        self._queue: asyncio.Queue | None = None
        self._refresh_lock: asyncio.Lock | None = None
        self._emit_handle = None
        self._expiry_handle = None
        self._art_tasks: dict[str, asyncio.Task] = {}
        self._art_failure_until: dict[str, float] = {}

    @property
    def active(self) -> bool:
        return bool(self._started and not self.failed)

    # ------------------------------------------------------------------
    # Public thread-safe API
    # ------------------------------------------------------------------

    def start(self) -> bool:
        if self._thread is not None:
            return self.active
        try:
            import dbus_next  # noqa: F401
        except Exception:  # noqa: BLE001 - optional dependency
            self.failed = True
            return False
        self._started = True
        self._thread = threading.Thread(
            target=self._thread_main, name="peelbar-mpris", daemon=True
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_requested = True
        loop = self._loop
        event = self._stop_event
        if loop is not None and event is not None:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def refresh(self) -> None:
        self._schedule()

    def set_selected_player(self, player: str | None) -> None:
        name = str(player or "").strip() or None
        if name == self._selected_player:
            return
        self._selected_player = name
        loop = self._loop
        if loop is None:
            return
        try:
            loop.call_soon_threadsafe(self._emit)
        except RuntimeError:
            pass

    # ------------------------------------------------------------------
    # Thread / asyncio lifecycle
    # ------------------------------------------------------------------

    def _fail(self, error: Exception | None = None) -> None:
        if self.failed:
            return
        self.failed = True
        if error is not None:
            print(
                f"peel-bar: MPRIS D-Bus watcher unavailable, "
                f"falling back to polling: {error}",
                flush=True,
            )
        callback = self.on_failure
        if callback is not None:
            try:
                callback()
            except Exception:  # noqa: BLE001 - keep shutdown safe
                pass

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._async_main())
        except Exception as exc:  # noqa: BLE001 - fall back to polling
            self._fail(exc)

    async def _async_main(self) -> None:
        from dbus_next.aio import MessageBus
        from dbus_next.constants import BusType
        from dbus_next.message import Message, MessageType

        self._message_cls = Message
        self._message_type = MessageType
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        self._queue = asyncio.Queue()
        self._refresh_lock = asyncio.Lock()
        if self._stop_requested:
            return
        try:
            bus = await MessageBus(bus_type=BusType.SESSION).connect()
        except Exception as exc:  # noqa: BLE001 - no session bus
            self._fail(exc)
            return
        self.bus = bus
        for rule in (
            "type='signal',interface='org.freedesktop.DBus.Properties',"
            "member='PropertiesChanged',path='/org/mpris/MediaPlayer2'",
            "type='signal',interface='org.freedesktop.DBus',"
            "member='NameOwnerChanged',arg0namespace='org.mpris.MediaPlayer2'",
            "type='signal',interface='org.mpris.MediaPlayer2.Player',"
            "member='Seeked',path='/org/mpris/MediaPlayer2'",
        ):
            await self._call(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="AddMatch",
                signature="s",
                body=[rule],
            )
        bus.add_message_handler(self._handle_message)
        try:
            await self._refresh(debounce=False)
        except Exception as exc:  # noqa: BLE001 - bus still usable
            print(f"peel-bar: MPRIS initial refresh failed: {exc}", flush=True)
        if self._stop_event.is_set():
            await self._shutdown()
            return
        worker = asyncio.create_task(self._worker())
        ticker = asyncio.create_task(self._position_ticker())
        try:
            await self._stop_event.wait()
        finally:
            worker.cancel()
            ticker.cancel()
            await asyncio.gather(worker, ticker, return_exceptions=True)
            await self._shutdown()

    async def _shutdown(self) -> None:
        for handle in (self._emit_handle, self._expiry_handle):
            if handle is not None:
                handle.cancel()
        self._emit_handle = None
        self._expiry_handle = None
        for task in list(self._art_tasks.values()):
            task.cancel()
        self._art_tasks.clear()
        if self.bus is not None:
            try:
                self.bus.disconnect()
            except Exception:  # noqa: BLE001
                pass
            self.bus = None

    # ------------------------------------------------------------------
    # D-Bus helpers
    # ------------------------------------------------------------------

    async def _call(self, **kwargs):
        if self.bus is None:
            return None
        message = self._message_cls(**kwargs)
        reply = await self.bus.call(message)
        if reply and reply.message_type == self._message_type.METHOD_RETURN:
            return reply.body
        return None

    async def _list_players(self) -> list[str]:
        body = await self._call(
            destination="org.freedesktop.DBus",
            path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus",
            member="ListNames",
        )
        if not body:
            return []
        names = unwrap(body[0]) or []
        return sorted(
            name
            for name in names
            if name.startswith(MPRIS_PREFIX)
            and name not in IGNORED_PLAYERS
            and _short_player(name) not in IGNORED_PLAYERS
        )

    async def _get_player(self, name: str):
        body = await self._call(
            destination=name,
            path=PLAYER_PATH,
            interface="org.freedesktop.DBus.Properties",
            member="GetAll",
            signature="s",
            body=[PLAYER_IFACE],
        )
        if not body:
            return None
        return unwrap(body[0]) or {}

    def _schedule(self) -> None:
        loop = self._loop
        queue = self._queue
        if loop is None or queue is None:
            return
        try:
            loop.call_soon_threadsafe(queue.put_nowait, None)
        except RuntimeError:
            pass

    # ------------------------------------------------------------------
    # State building
    # ------------------------------------------------------------------

    def _art_path(self, url) -> str:
        if not isinstance(url, str) or not url:
            return ""
        if url.startswith(("http://", "https://")):
            cached = art_to_path(url, fetch=False)
            if cached:
                return cached
            now = time.monotonic()
            if now < self._art_failure_until.get(url, 0.0):
                return ""
            if url not in self._art_tasks:
                try:
                    self._art_tasks[url] = asyncio.create_task(
                        self._fetch_art(url)
                    )
                except RuntimeError:
                    pass
            return ""
        return art_to_path(url, fetch=False)

    async def _fetch_art(self, url: str) -> None:
        try:
            path = await asyncio.to_thread(art_to_path, url, True)
        except Exception:  # noqa: BLE001 - artwork is best effort
            path = ""
        self._art_tasks.pop(url, None)
        if path:
            self._schedule_emit()
        else:
            self._art_failure_until[url] = time.monotonic() + ART_FAILURE_TTL

    def _candidates(self) -> list[tuple[str, dict]]:
        now = time.monotonic()
        candidates: list[tuple[str, dict]] = []
        for name, props in list(self.players.items()):
            status = str(props.get("PlaybackStatus") or "Stopped")
            if status not in ("Playing", "Paused", "Stopped"):
                continue
            meta = props.get("Metadata") or {}
            if not isinstance(meta, dict):
                meta = {}
            title = first_text(str(meta.get("xesam:title") or ""))
            if status == "Stopped":
                # Players often report Stopped while switching tracks. Keep
                # the previous snapshot for a short grace period.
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
                try:
                    length_us = float(meta.get("mpris:length") or 0)
                except (TypeError, ValueError):
                    length_us = 0.0
                try:
                    position_us = float(props.get("Position") or 0)
                except (TypeError, ValueError):
                    position_us = 0.0
                length = max(0.0, length_us / 1_000_000.0)
                position = max(0.0, position_us / 1_000_000.0)
                if length > 0:
                    position = min(position, length)
                loop = str(props.get("LoopStatus") or "None")
                if loop not in ("None", "Track", "Playlist"):
                    loop = "None"
                player = _short_player(name)
                base = {
                    "visible": True,
                    "status": status.lower(),
                    "title": title,
                    "artist": first_text(
                        ", ".join(str(artist) for artist in artists if artist)
                    ),
                    "album": first_text(str(meta.get("xesam:album") or "")),
                    "art": self._art_path(meta.get("mpris:artUrl")),
                    "player": player,
                    "player_icon": player_icon(player),
                    "shuffle": bool(props.get("Shuffle")),
                    "loop": loop,
                    "can_seek": bool(props.get("CanSeek", False)),
                    "position": position,
                    "length": length,
                    "position_text": format_track_time(position),
                    "length_text": format_track_time(length),
                }
                self.last_good[name] = base
            elif name in self.last_good:
                # Bridge transient metadata updates so the card does not
                # flash or switch players while reloading.
                base = dict(self.last_good[name])
                base["status"] = status.lower()
            else:
                continue
            candidates.append((name, dict(base)))
        candidates.sort(key=lambda item: item[0])
        return candidates

    def _selected_index(self, candidates: list[tuple[str, dict]]) -> int:
        wanted = _full_player(self._selected_player)
        if wanted:
            for index, (name, _) in enumerate(candidates):
                if name == wanted:
                    return index
        for status in ("playing", "paused"):
            for index, (_, payload) in enumerate(candidates):
                if payload.get("status") == status:
                    return index
        return 0

    def _build_state(self) -> dict:
        candidates = self._candidates()
        if not candidates:
            return empty_mpris()
        index = self._selected_index(candidates)
        state = dict(candidates[index][1])
        state["index"] = index + 1
        state["count"] = len(candidates)
        state["players"] = [
            {
                "index": position,
                "player": payload.get("player") or _short_player(name),
                "label": player_label(_short_player(name)),
                "active": position == index + 1,
            }
            for position, (name, payload) in enumerate(candidates, start=1)
        ]
        return state

    def _emit(self) -> None:
        if self._emit_handle is not None:
            self._emit_handle.cancel()
            self._emit_handle = None
        state = self._build_state()
        if state != self.last_state:
            self.last_state = copy.deepcopy(state)
            try:
                self.callback(copy.deepcopy(state))
            except Exception as exc:  # noqa: BLE001 - keep watcher alive
                print(f"peel-bar: MPRIS callback failed: {exc}", flush=True)
        self._schedule_expiry()

    def _schedule_emit(self) -> None:
        loop = self._loop
        if loop is None:
            return
        if self._emit_handle is not None:
            self._emit_handle.cancel()
        self._emit_handle = loop.call_later(EMIT_DEBOUNCE, self._emit)

    def _schedule_expiry(self) -> None:
        loop = self._loop
        if loop is None:
            return
        if self._expiry_handle is not None:
            self._expiry_handle.cancel()
            self._expiry_handle = None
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
            self._expiry_handle = loop.call_later(
                earliest + 0.02, self._emit
            )

    # ------------------------------------------------------------------
    # Refresh loop and signal worker
    # ------------------------------------------------------------------

    async def _refresh(self, debounce: bool = True) -> None:
        if self._refresh_lock is None:
            return
        async with self._refresh_lock:
            try:
                names = await asyncio.wait_for(self._list_players(), 1.0)
            except Exception:  # noqa: BLE001 - keep previous state
                names = list(self.players)
            for stale in [name for name in self.players if name not in names]:
                del self.players[stale]
                self.last_good.pop(stale, None)
                self.stop_since.pop(stale, None)
            for name in names:
                try:
                    props = await asyncio.wait_for(
                        self._get_player(name), 1.0
                    )
                except Exception:  # noqa: BLE001 - player mid-transition
                    props = None
                if props is None:
                    continue
                self.players[name] = props
        if debounce:
            self._schedule_emit()
        else:
            self._emit()

    async def _worker(self) -> None:
        queue = self._queue
        if queue is None:
            return
        while True:
            await queue.get()
            while not queue.empty():
                queue.get_nowait()
            try:
                await self._refresh()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep worker alive
                print(f"peel-bar: MPRIS refresh failed: {exc}", flush=True)

    async def _position_ticker(self) -> None:
        while True:
            await asyncio.sleep(POSITION_INTERVAL)
            if not any(
                str(props.get("PlaybackStatus") or "") == "Playing"
                for props in list(self.players.values())
            ):
                continue
            try:
                await self._refresh(debounce=False)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep ticker alive
                print(f"peel-bar: MPRIS position tick failed: {exc}", flush=True)

    def _handle_message(self, msg) -> None:
        if self._message_type is not None and msg.message_type != self._message_type.SIGNAL:
            return
        try:
            if (
                msg.interface == "org.freedesktop.DBus.Properties"
                and msg.member == "PropertiesChanged"
                and msg.path == PLAYER_PATH
            ):
                body = unwrap(msg.body) or []
                if body and body[0] == PLAYER_IFACE:
                    changed = (
                        body[1]
                        if len(body) > 1 and isinstance(body[1], dict)
                        else {}
                    )
                    invalidated = (
                        body[2]
                        if len(body) > 2 and isinstance(body[2], list)
                        else []
                    )
                    keys = set(changed) | set(invalidated)
                    if keys & {
                        "PlaybackStatus",
                        "Metadata",
                        "Shuffle",
                        "LoopStatus",
                        "Position",
                        "CanSeek",
                    }:
                        self._schedule()
            elif (
                msg.interface == PLAYER_IFACE
                and msg.member == "Seeked"
                and msg.path == PLAYER_PATH
            ):
                self._schedule()
            elif (
                msg.interface == "org.freedesktop.DBus"
                and msg.member == "NameOwnerChanged"
            ):
                body = unwrap(msg.body) or []
                if body and str(body[0]).startswith(MPRIS_PREFIX):
                    self._schedule()
        except Exception as exc:  # noqa: BLE001 - ignore malformed signals
            print(f"peel-bar: MPRIS signal error: {exc}", flush=True)


__all__ = ["MprisWatcher", "first_text", "unwrap"]
