"""Core dock client parsing, tag state and window snapshots."""

from __future__ import annotations

from typing import Any, Iterable

CLIENT_ACTION_FUNCTIONS = {
    "maximize": "togglemaximizescreen",
    "fullscreen": "togglefullscreen",
    "float": "togglefloating",
    "center": "centerwin",
    "minimize": "minimized",
    "global": "toggleglobal",
    "close": "killclient",
    "kill": "killclient,force",
}


def _int_tags(values: Any) -> tuple[int, ...]:
    if not isinstance(values, (list, tuple, set, frozenset)):
        return ()
    tags: list[int] = []
    for value in values:
        if isinstance(value, bool):
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number > 0 and number not in tags:
            tags.append(number)
    return tuple(tags)


def _client_id(client: dict) -> int:
    value = client.get("id")
    if isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _monitor_geometry(source: Any) -> tuple[int, int, int, int] | None:
    if not isinstance(source, dict):
        return None
    try:
        x = int(round(float(source.get("x", 0))))
        y = int(round(float(source.get("y", 0))))
        width = int(round(float(source.get("width", 0))))
        height = int(round(float(source.get("height", 0))))
    except (TypeError, ValueError, OverflowError):
        return None
    if width <= 0 or height <= 0:
        return None
    return (x, y, width, height)


def pair_monitor_names(
    gdk_geometries: Iterable[Any],
    monitors: dict[str, Any],
    *,
    tolerance_px: int = 4,
    tolerance_ratio: float = 0.02,
    position_tolerance: int = 8,
) -> list[str | None]:
    """Pair GDK monitor geometries with Mango monitor names.

    Wayland compositors and GDK can disagree by a pixel or two after scaling
    (for example Mango reporting 1599x899 while GDK reports 1600x900), so an
    exact geometry match is too brittle. Match by position/size within a small
    tolerance, then fall back to size-only and finally a sole remaining pair.
    """
    geometries: list[tuple[int, int, int, int] | None] = []
    for raw in gdk_geometries:
        try:
            values = tuple(int(round(float(value))) for value in raw)
        except (TypeError, ValueError, OverflowError):
            values = ()
        if len(values) != 4 or values[2] <= 0 or values[3] <= 0:
            geometries.append(None)
        else:
            geometries.append(values)  # type: ignore[arg-type]

    candidates: dict[str, tuple[int, int, int, int]] = {}
    for name, source in (monitors or {}).items():
        if not isinstance(name, str) or not name:
            continue
        geometry = _monitor_geometry(source)
        if geometry is not None:
            candidates[name] = geometry

    result: list[str | None] = [None] * len(geometries)
    used: set[str] = set()

    def tolerance(a: int, b: int) -> int:
        return max(int(tolerance_px), int(round(max(a, b) * tolerance_ratio)))

    def assign_pass(use_position: bool) -> None:
        pairs: list[tuple[int, int, str]] = []
        for gdk_index, geometry in enumerate(geometries):
            if geometry is None or result[gdk_index] is not None:
                continue
            gx, gy, gw, gh = geometry
            for name, candidate in candidates.items():
                if name in used:
                    continue
                mx, my, mw, mh = candidate
                dx = abs(gx - mx)
                dy = abs(gy - my)
                dw = abs(gw - mw)
                dh = abs(gh - mh)
                if dw > tolerance(gw, mw) or dh > tolerance(gh, mh):
                    continue
                if use_position:
                    if dx > position_tolerance or dy > position_tolerance:
                        continue
                    score = dx + dy + dw + dh
                else:
                    score = (dw + dh) * 4 + dx + dy
                pairs.append((score, gdk_index, name))
        pairs.sort(key=lambda item: (item[0], item[1], item[2]))
        for _score, gdk_index, name in pairs:
            if result[gdk_index] is None and name not in used:
                result[gdk_index] = name
                used.add(name)

    assign_pass(True)
    assign_pass(False)

    unmatched = [
        index
        for index, geometry in enumerate(geometries)
        if geometry is not None and result[index] is None
    ]
    unused = [name for name in candidates if name not in used]
    if len(unmatched) == 1 and len(unused) == 1:
        result[unmatched[0]] = unused[0]
    return result


def parse_all_tags(payload: Any) -> tuple[dict[str, frozenset[int]], dict[str, tuple[int, ...]]]:
    """Return ``(active_tags, tag_indices)`` keyed by monitor name."""
    active: dict[str, frozenset[int]] = {}
    indices: dict[str, tuple[int, ...]] = {}
    entries: list = []
    if isinstance(payload, dict):
        raw = payload.get("all_tags")
        if isinstance(raw, list):
            entries = raw
        elif "monitor" in payload and "tags" in payload:
            entries = [payload]
    elif isinstance(payload, list):
        entries = payload

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        monitor = entry.get("monitor")
        if not isinstance(monitor, str) or not monitor:
            continue
        tags = entry.get("tags")
        tags = tags if isinstance(tags, list) else []
        parsed: list[int] = []
        active_set: set[int] = set()
        for tag in tags:
            if not isinstance(tag, dict):
                continue
            try:
                index = int(tag.get("index"))
            except (TypeError, ValueError):
                continue
            if index <= 0:
                continue
            if index not in parsed:
                parsed.append(index)
            if tag.get("is_active"):
                active_set.add(index)
        indices[monitor] = tuple(sorted(parsed))
        active[monitor] = frozenset(active_set)
    return active, indices


def refresh_remembered_tags(
    clients: dict[int, dict], remembered: dict[int, tuple[int, ...]]
) -> None:
    """Remember each client's tags while they are visible in Mango's IPC.

    Mango clears ``tags`` when a window is minimized, so the dock has to keep
    the last real tag set to keep showing minimized windows on their original
    tag (matching the old eww bar).
    """
    for client_id, client in clients.items():
        if not isinstance(client, dict) or client.get("is_minimized"):
            continue
        tags = _int_tags(client.get("tags"))
        if tags:
            remembered[client_id] = tags
    for client_id in list(remembered):
        if client_id not in clients:
            del remembered[client_id]


def remember_minimized_guesses(
    clients: dict[int, dict],
    active_tags: dict[str, frozenset[int]],
    remembered: dict[int, tuple[int, ...]],
) -> None:
    """Seed tag memory for windows that were minimized before the dock saw them."""
    for client_id, client in clients.items():
        if not isinstance(client, dict) or not client.get("is_minimized"):
            continue
        # Mango parks minimized windows in the scratchpad, so is_scratchpad is
        # expected here; only named scratchpad windows stay excluded.
        if client.get("is_namedscratchpad"):
            continue
        if client_id in remembered:
            continue
        monitor = str(client.get("monitor") or "")
        active = active_tags.get(monitor) or frozenset()
        if active:
            remembered[client_id] = tuple(sorted(active))


def client_display_tags(
    client: dict,
    active_tags: Iterable[int] | None = None,
    remembered_tags: Iterable[int] | None = None,
) -> tuple[int, ...]:
    """Tags to show/use for a client, including minimized tag memory."""
    if client.get("is_minimized"):
        remembered = _int_tags(remembered_tags)
        if remembered:
            return remembered
        return _int_tags(active_tags)
    return _int_tags(client.get("tags"))


def client_on_active_tag(
    client: dict,
    active_tags: Iterable[int] | None,
    remembered_tags: Iterable[int] | None = None,
) -> bool:
    """Whether a client belongs on its monitor's currently selected tag."""
    if client.get("is_namedscratchpad"):
        return False
    active = set(_int_tags(active_tags))
    if not active:
        # Tag state is not available yet: keep the old per-monitor behaviour
        # instead of blanking the dock.
        return True

    if client.get("is_minimized"):
        # Mango sets is_scratchpad on minimized windows; tag memory is what
        # decides whether they belong to the current view.
        known = set(_int_tags(remembered_tags))
        if known and not (known & active):
            return False
        return True

    if client.get("is_scratchpad"):
        return False
    tags = set(_int_tags(client.get("tags")))
    if not tags:
        return True
    if tags & active:
        return True
    # Mango can report windows as visible even when their tag set does not
    # mention the active tag (e.g. globally visible windows). Keep those too.
    return bool(client.get("is_visible"))


def current_tag_clients(
    clients: dict[int, dict] | Iterable[dict],
    monitor_name: str,
    active_tags: Iterable[int] | None = None,
    remembered_tags: dict[int, tuple[int, ...]] | None = None,
) -> list[dict]:
    """Return clients on ``monitor_name`` that are visible on the active tag."""
    values = clients.values() if isinstance(clients, dict) else clients
    result: list[dict] = []
    memory = remembered_tags or {}
    for client in values:
        if not isinstance(client, dict):
            continue
        if str(client.get("monitor") or "") != monitor_name:
            continue
        remembered = None
        if isinstance(clients, dict):
            remembered = memory.get(client.get("id"))  # type: ignore[arg-type]
        if client_on_active_tag(client, active_tags, remembered):
            result.append(client)
    result.sort(key=_client_id)
    return result


def dock_window_snapshot(windows: Iterable[Any] | None) -> list[dict]:
    """Normalize grouped dock windows for the context-menu window switcher."""
    result: list[dict] = []
    seen: set[int] = set()
    for window in windows or []:
        if not isinstance(window, dict):
            continue
        client_id = client_window_id(window)
        if not isinstance(client_id, int) or client_id in seen:
            continue
        seen.add(client_id)
        result.append(
            {
                "client_id": client_id,
                "title": str(window.get("title") or "Untitled"),
                "appid": str(window.get("appid") or ""),
                "focused": bool(
                    window.get("focused") or window.get("is_focused")
                ),
                "minimized": bool(
                    window.get("minimized") or window.get("is_minimized")
                ),
            }
        )
    return result


def client_window_id(client: Any) -> int | None:
    """Return a client's integer window id from a full client or dock item."""
    if not isinstance(client, dict):
        return None
    value = client.get("client_id", client.get("id"))
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number

