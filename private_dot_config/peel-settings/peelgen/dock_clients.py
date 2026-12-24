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


CLIENT_STATE_MENU = (
    ("maximize", "Maximize", "Maximize window", "is_maximized"),
    ("fullscreen", "Fullscreen", "Toggle fullscreen", "is_fullscreen"),
    ("minimize", "Minimize", "Minimize or restore window", "is_minimized"),
    None,
    ("float", "Floating", "Toggle floating", "is_floating"),
    ("global", "Global", "Toggle global", "is_global"),
)

CLIENT_ACTION_MENU = (
    ("copy", "Copy Window Title", "Copy window title to clipboard", False),
    ("close", "Close Window", "Close window", False),
    ("kill", "Force Kill Window", "Force kill window", True),
)


def client_context_menu_sections(data: dict) -> list[dict]:
    """Build vertical GTK menu sections and submenus from a client snapshot."""
    state_items: list[dict] = []
    for entry in CLIENT_STATE_MENU:
        if entry is None:
            state_items.append({"separator": True})
            continue
        action, label, tooltip, flag = entry
        state_items.append(
            {
                "label": label,
                "tooltip": tooltip,
                "active": bool(data.get(flag)),
                "action": action,
                "argument": "",
            }
        )
    sections: list[dict] = [
        {
            "label": "Window State",
            "submenu": "window-state",
            "items": state_items,
        }
    ]

    tag_items: list[dict] = []
    for tag in data.get("tags") or []:
        if not isinstance(tag, dict):
            continue
        number = tag.get("n")
        if number is None:
            continue
        tag_items.append(
            {
                "label": f"Tag {number}",
                "tooltip": f"Move to tag {number}",
                "active": bool(tag.get("active")),
                "action": "tag",
                "argument": str(number),
            }
        )
    if tag_items:
        sections.append(
            {
                "label": "Move to Tag",
                "submenu": "move-tag",
                "items": tag_items,
            }
        )

    monitor_items: list[dict] = []
    for monitor in data.get("monitors") or []:
        if not isinstance(monitor, dict):
            continue
        name = str(monitor.get("name") or "")
        if not name:
            continue
        monitor_items.append(
            {
                "label": name,
                "tooltip": f"Move to {name}",
                "active": bool(monitor.get("active")),
                "action": "monitor",
                "argument": name,
            }
        )
    if len(monitor_items) > 1:
        sections.append(
            {
                "label": "Move to Monitor",
                "submenu": "move-monitor",
                "items": monitor_items,
            }
        )

    sections.append({"separator": True})
    for action, label, tooltip, danger in CLIENT_ACTION_MENU:
        sections.append(
            {
                "label": label,
                "tooltip": tooltip,
                "action": action,
                "argument": "",
                "danger": danger,
            }
        )
    return sections


def update_dock_pins(
    items: Iterable[dict],
    client: dict,
    desktop_id: str | None,
    *,
    matches_pin,
    pin: bool,
) -> tuple[list[dict], bool]:
    """Add or remove the client's dock pin, returning (items, changed)."""
    result = [dict(item) for item in items if isinstance(item, dict)]
    pinned_index = None
    for index, item in enumerate(result):
        if item.get("type") not in ("app", "command"):
            continue
        if matches_pin(item, client):
            pinned_index = index
            break
    if pin:
        if pinned_index is not None:
            return result, False
        clean_id = str(desktop_id or "").strip()
        if not clean_id:
            return result, False
        if any(
            item.get("type") == "app" and item.get("id") == clean_id
            for item in result
        ):
            return result, False
        result.append({"type": "app", "id": clean_id})
        return _normalize_pinned_entries(result), True
    if pinned_index is None:
        return result, False
    del result[pinned_index]
    return _normalize_pinned_entries(result), True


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


def client_group_key(client: Any) -> tuple:
    """Group a window into a macOS-like dock app icon."""
    if not isinstance(client, dict):
        return ("invalid", id(client))
    appid = str(client.get("appid") or "").strip().casefold()
    if appid:
        return ("app", appid)
    return ("client", client_window_id(client))


def compose_dock_items(
    pinned: Iterable[dict],
    clients: Iterable[dict],
    *,
    matches_pin,
    make_client_item,
    include_unpinned: bool = True,
    group_key=None,
) -> list[dict]:
    """Build the dock with pinned items fixed in place.

    Pinned entries keep their configured order and zone no matter which apps
    are running. Matching windows are attached to each pinned app/command as
    ``windows`` so the dock can show running indicators and hover previews.
    Unpinned windows are grouped into one active icon per application (macOS
    style) and placed to the left of the pinned zone.
    """
    client_list = [client for client in clients if isinstance(client, dict)]
    remaining = list(client_list)
    pinned_out: list[dict] = []
    for source_index, raw in enumerate(pinned):
        if not isinstance(raw, dict):
            continue
        entry = dict(raw)
        entry["source_index"] = source_index
        if entry.get("type") in ("app", "command"):
            matched_here = [
                client
                for client in client_list
                if client in remaining and matches_pin(entry, client)
            ]
            for client in matched_here:
                remaining.remove(client)
            windows = [
                make_client_item(client, None) for client in matched_here
            ]
            if windows:
                entry["windows"] = windows
                entry["window_count"] = len(windows)
        pinned_out.append(entry)

    active: list[dict] = []
    if include_unpinned:
        key_for = group_key or client_group_key
        groups: list[list[dict]] = []
        lookup: dict[tuple, list[dict]] = {}
        for client in remaining:
            key = key_for(client)
            group = lookup.get(key)
            if group is None:
                group = []
                lookup[key] = group
                groups.append(group)
            group.append(client)
        for group in groups:
            item = make_client_item(group[0], None)
            windows = [make_client_item(client, None) for client in group]
            item["windows"] = windows
            item["window_count"] = len(windows)
            item["focused"] = any(bool(window.get("focused")) for window in windows)
            if all(bool(window.get("minimized")) for window in windows):
                item["minimized"] = True
            active.append(item)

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


def dock_row_positions(
    window_width: float,
    widths: Iterable[float],
    gap: float,
    shifts: dict[int, float] | None = None,
) -> tuple[float, list[dict]]:
    """Place dock entries in a fixed row centred inside the dock window.

    Positions depend only on base widths and optional transition shifts; hover
    magnification changes icon size in place and never reflows the row, so
    pinned items do not drift while the pointer moves across the dock.
    """
    width_list = [max(0.0, float(width)) for width in widths]
    row_w = sum(width_list) + gap * max(0, len(width_list) - 1)
    cursor = (float(window_width) - row_w) / 2.0
    entries: list[dict] = []
    shift_map = shifts or {}
    for index, width in enumerate(width_list):
        x0 = cursor
        x1 = cursor + width
        center = (x0 + x1) / 2.0
        shift = float(shift_map.get(index, 0.0))
        if shift:
            x0 += shift
            x1 += shift
            center += shift
        entries.append(
            {
                "index": index,
                "x0": x0,
                "x1": x1,
                "center": center,
                "width": width,
                "shift": shift,
            }
        )
        cursor += width + gap
    return row_w, entries


PREVIEW_CARD_WIDTH = 216
PREVIEW_CARD_HEIGHT = 172
PREVIEW_CARD_GAP = 12
PREVIEW_CARD_PAD = 12
PREVIEW_CARD_MARGIN = 16
PREVIEW_MAX_COLUMNS = 4
PREVIEW_THUMB_PAD = 8
PREVIEW_THUMB_GAP = 7
PREVIEW_FOOTER_HEIGHT = 29
PREVIEW_THUMB_MAX_WIDTH = 200
PREVIEW_THUMB_MAX_HEIGHT = 184
PREVIEW_CONTROL_RADIUS = 10
PREVIEW_CONTROL_INSET = 14
PREVIEW_CONTROL_GAP = 4
PREVIEW_CONTROLS = ("pin", "maximize", "minimize", "close")


def preview_control_layout(
    card_w: int,
    card_h: int,
    *,
    radius: int = PREVIEW_CONTROL_RADIUS,
    inset: int = PREVIEW_CONTROL_INSET,
    gap: int = PREVIEW_CONTROL_GAP,
) -> dict:
    """Place pin on the left and maximize/minimize/close on the right."""
    del card_h
    width = max(1, int(card_w))
    r = max(1, int(radius))
    center_y = int(inset)
    close_x = width - int(inset)
    step = 2 * r + int(gap)
    centers = {
        "pin": (int(inset), center_y),
        "maximize": (close_x - 2 * step, center_y),
        "minimize": (close_x - step, center_y),
        "close": (close_x, center_y),
    }
    half = r + 1
    return {
        name: {
            "center": center,
            "radius": r,
            "rect": (center[0] - half, center[1] - half, 2 * half, 2 * half),
        }
        for name, center in centers.items()
    }


def preview_card_size(monitor_width: int, monitor_height: int) -> dict:
    """Fit the preview thumbnail(s) to the monitor's aspect ratio.

    Every window card on a monitor gets the same thumbnail box, so windows
    with different native shapes still occupy the same preview space.
    """
    try:
        width = float(monitor_width)
        height = float(monitor_height)
    except (TypeError, ValueError):
        width, height = 0.0, 0.0
    if width <= 0 or height <= 0:
        aspect = 16.0 / 10.0
    else:
        aspect = max(0.25, min(6.0, width / height))
    max_w = float(PREVIEW_THUMB_MAX_WIDTH)
    max_h = float(PREVIEW_THUMB_MAX_HEIGHT)
    if aspect >= max_w / max_h:
        thumb_w = PREVIEW_THUMB_MAX_WIDTH
        thumb_h = max(1, int(max_w / aspect + 0.5))
    else:
        thumb_h = PREVIEW_THUMB_MAX_HEIGHT
        thumb_w = max(1, int(max_h * aspect + 0.5))
    card_w = thumb_w + 2 * PREVIEW_THUMB_PAD
    card_h = (
        2 * PREVIEW_THUMB_PAD
        + thumb_h
        + PREVIEW_THUMB_GAP
        + PREVIEW_FOOTER_HEIGHT
    )
    return {
        "aspect": aspect,
        "thumb_w": thumb_w,
        "thumb_h": thumb_h,
        "card_w": card_w,
        "card_h": card_h,
    }


def preview_grid_layout(
    count: int,
    monitor_width: int,
    *,
    card_w: int = PREVIEW_CARD_WIDTH,
    card_h: int = PREVIEW_CARD_HEIGHT,
    gap: int = PREVIEW_CARD_GAP,
    pad: int = PREVIEW_CARD_PAD,
    max_cols: int = PREVIEW_MAX_COLUMNS,
    margin: int = PREVIEW_CARD_MARGIN,
) -> dict:
    """Return popup geometry for a macOS-style row/grid of window cards."""
    try:
        count = max(0, int(count))
    except (TypeError, ValueError):
        count = 0
    if count == 0:
        return {
            "cols": 0,
            "rows": 0,
            "width": 0,
            "height": 0,
            "card_w": card_w,
            "card_h": card_h,
            "gap": gap,
            "pad": pad,
        }
    try:
        monitor_width = int(monitor_width)
    except (TypeError, ValueError):
        monitor_width = card_w + 2 * (pad + margin)
    available = max(card_w, monitor_width - 2 * margin - 2 * pad)
    fit = max(1, (available + gap) // (card_w + gap))
    cols = min(count, max(1, int(max_cols)), fit)
    rows = (count + cols - 1) // cols
    width = cols * card_w + (cols - 1) * gap + 2 * pad
    height = rows * card_h + (rows - 1) * gap + 2 * pad
    return {
        "cols": cols,
        "rows": rows,
        "width": width,
        "height": height,
        "card_w": card_w,
        "card_h": card_h,
        "gap": gap,
        "pad": pad,
    }

