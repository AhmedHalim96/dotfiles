"""Pure helpers for dock client filtering, menus and client actions.

Kept stdlib-only so the logic can be unit-tested without GTK or a running
compositor. The dock mixes these with its GTK/layer-shell code.
"""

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


def client_context_data(
    client: dict,
    *,
    icon: str,
    tag_indices: Iterable[int] | None,
    monitor_names: Iterable[str] | None,
    remembered_tags: Iterable[int] | None = None,
) -> dict:
    """Build the same snapshot the eww context menu used."""
    appid = str(client.get("appid") or "").strip() or "unknown"
    client_tags = set(
        client_display_tags(client, active_tags=None, remembered_tags=remembered_tags)
    )
    indices = _int_tags(tag_indices) or tuple(sorted(client_tags))
    tags = [{"n": index, "active": index in client_tags} for index in indices]

    names = [str(name) for name in (monitor_names or []) if str(name)]
    client_monitor = str(client.get("monitor") or "")
    if client_monitor and client_monitor not in names:
        names.append(client_monitor)
    monitors = [
        {"name": name, "active": name == client_monitor} for name in names
    ]

    return {
        "id": client.get("id"),
        "title": str(client.get("title") or "Untitled"),
        "appid": appid,
        "icon": str(icon or "application-x-executable"),
        "is_floating": bool(client.get("is_floating")),
        "is_maximized": bool(client.get("is_maximized")),
        "is_fullscreen": bool(client.get("is_fullscreen")),
        "is_global": bool(client.get("is_global")),
        "is_minimized": bool(client.get("is_minimized")),
        "tags": tags,
        "monitors": monitors,
    }


def client_action_function(action: str) -> str | None:
    """Map a context-menu action name to its mmsg dispatch function."""
    return CLIENT_ACTION_FUNCTIONS.get(action)

def _normalize_pinned_entries(entries: list[dict]) -> list[dict]:
    """Drop separators that would dangle after active pins move out."""
    result: list[dict] = []
    for entry in entries:
        is_sep = entry.get("type") == "separator"
        if is_sep and (not result or result[-1].get("type") == "separator"):
            continue
        result.append(entry)
    while result and result[-1].get("type") == "separator":
        result.pop()
    return result


def has_dock_content(items: Iterable[dict]) -> bool:
    """Whether a dock item list contains anything besides bare separators."""
    return any(
        isinstance(item, dict) and item.get("type") != "separator"
        for item in items
    )


def compose_dock_items(
    pinned: Iterable[dict],
    clients: Iterable[dict],
    *,
    matches_pin,
    make_client_item,
) -> list[dict]:
    """Build the two-zone dock: active clients | separator | pinned items.

    Pinned items matching an active client move into the active zone (keeping
    their source index as the stable identity for the slide animation); once
    the client goes away the pin reappears in the pinned zone.
    """
    remaining = list(clients)
    active: list[dict] = []
    pinned_out: list[dict] = []
    for source_index, raw in enumerate(pinned):
        if not isinstance(raw, dict):
            continue
        entry = dict(raw)
        entry["source_index"] = source_index
        if entry.get("type") in ("app", "command"):
            matches = [client for client in remaining if matches_pin(entry, client)]
            if matches:
                for match_index, client in enumerate(matches):
                    remaining.remove(client)
                    active.append(
                        make_client_item(
                            client,
                            source_index if match_index == 0 else None,
                        )
                    )
                continue
        pinned_out.append(entry)
    for client in remaining:
        active.append(make_client_item(client, None))
    pinned_out = _normalize_pinned_entries(pinned_out)
    result = list(active)
    if active and pinned_out:
        result.append({"type": "separator"})
    result.extend(pinned_out)
    return result


def dock_item_identity(item: Any) -> tuple:
    """Stable key used to animate an item across layout changes."""
    if not isinstance(item, dict):
        return ("unknown", id(item))
    kind = item.get("type")
    if kind == "separator":
        source = item.get("source_index")
        if isinstance(source, int) and not isinstance(source, bool):
            return ("pin", source)
        return ("section-separator",)
    if kind == "client":
        pin_source = item.get("pin_source_index")
        if isinstance(pin_source, int) and not isinstance(pin_source, bool):
            return ("pin", pin_source)
        return ("client", item.get("client_id"))
    source = item.get("source_index")
    if isinstance(source, int) and not isinstance(source, bool):
        return ("pin", source)
    return ("item", kind, item.get("id"))

