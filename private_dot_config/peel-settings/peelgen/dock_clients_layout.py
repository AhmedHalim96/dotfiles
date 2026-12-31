"""Dock pin management, item composition and preview layout geometry."""

from __future__ import annotations

from typing import Any, Iterable

from .dock_clients_core import CLIENT_ACTION_FUNCTIONS, client_window_id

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


def merge_preview_clients(
    existing: Iterable[Any], windows: Iterable[Any]
) -> list[dict]:
    """Merge a refreshed window list into open preview cards in place.

    Cards for windows that remain open keep their current order so closing
    one preview never reshuffles the others; removed windows are dropped and
    newly opened ones are appended.
    """
    by_id: dict[int, dict] = {}
    ordered_new: list[dict] = []
    for window in windows or []:
        if not isinstance(window, dict):
            continue
        cid = client_window_id(window)
        if not isinstance(cid, int) or cid in by_id:
            continue
        copy = dict(window)
        by_id[cid] = copy
        ordered_new.append(copy)
    result: list[dict] = []
    seen: set[int] = set()
    for old in existing or []:
        if not isinstance(old, dict):
            continue
        cid = client_window_id(old)
        if isinstance(cid, int) and cid in by_id and cid not in seen:
            result.append(by_id[cid])
            seen.add(cid)
    for window in ordered_new:
        cid = client_window_id(window)
        if isinstance(cid, int) and cid not in seen:
            result.append(window)
            seen.add(cid)
    return result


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
        appid = str(item.get("appid") or "").strip().casefold()
        if appid:
            return ("client-app", appid)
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


def window_count_badge_text(count: Any) -> str:
    """Return the short count label shown on a grouped dock icon."""
    try:
        number = int(count)
    except (TypeError, ValueError, OverflowError):
        return ""
    if number <= 1:
        return ""
    if number > 9:
        return "9+"
    return str(number)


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
PREVIEW_CONTROLS = ("global", "maximize", "minimize", "close", "floating")


def preview_control_layout(
    card_w: int,
    card_h: int,
    *,
    radius: int = PREVIEW_CONTROL_RADIUS,
    inset: int = PREVIEW_CONTROL_INSET,
    gap: int = PREVIEW_CONTROL_GAP,
) -> dict:
    """Place global on the left, window actions on the right, floating at bottom-right."""
    width = max(1, int(card_w))
    height = max(1, int(card_h))
    r = max(1, int(radius))
    center_y = int(inset)
    close_x = width - int(inset)
    floating_y = int(
        round(height - PREVIEW_THUMB_PAD - PREVIEW_FOOTER_HEIGHT / 2.0)
    )
    step = 2 * r + int(gap)
    centers = {
        "global": (int(inset), center_y),
        "maximize": (close_x - 2 * step, center_y),
        "minimize": (close_x - step, center_y),
        "close": (close_x, center_y),
        "floating": (close_x, floating_y),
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
