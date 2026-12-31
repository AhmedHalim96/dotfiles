"""Pure notification state and persistence helpers.

The notification daemon and the overlay both need the same serialisable model.
Keeping it stdlib-only means it can be unit-tested without D-Bus or GTK, while
the daemon adds the ``org.freedesktop.Notifications`` protocol on top.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import re
import struct
import time
import zlib
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote, urlparse


APP_NAME = "Peel Notifications"
APP_ID = "peel-notify"
DAEMON_VERSION = "1.0.0"
SPEC_VERSION = "1.2"

DEFAULT_TIMEOUT_MS = 5000
MAX_HISTORY = 80
MAX_SUMMARY = 300
MAX_BODY = 6000
MAX_APP_NAME = 120
MAX_ACTIONS = 8
MAX_ICON_BYTES = 2 * 1024 * 1024

DBUS_NAME = "org.freedesktop.Notifications"
DBUS_PATH = "/org/freedesktop/Notifications"
UI_BUS_NAME = "dev.ahmed.PeelNotify"
UI_PATH = "/dev/ahmed/PeelNotify"
UI_INTERFACE = "dev.ahmed.PeelNotify"

CAPABILITIES = ["actions", "body", "body-markup", "icon-static", "persistence"]


def default_state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local/state"
    return root / "peel-notify"


def default_state_path() -> Path:
    override = os.environ.get("PEEL_NOTIFY_STATE")
    return Path(override) if override else default_state_dir() / "state.json"


def default_images_dir(state_path: Path | str | None = None) -> Path:
    if state_path is not None:
        return Path(state_path).parent / "images"
    return default_state_dir() / "images"


def unwrap(value: Any) -> Any:
    """Recursively turn D-Bus variants into native Python values."""
    if hasattr(value, "value") and not isinstance(value, (str, bytes, dict, list)):
        return unwrap(value.value)
    if isinstance(value, dict):
        return {unwrap(key): unwrap(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [unwrap(item) for item in value]
    return value


def _clean_text(value: Any, limit: int, *, single_line: bool = False) -> str:
    text = str(value) if value is not None else ""
    text = text.replace("\x00", "")
    if single_line:
        text = " ".join(text.split())
    else:
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _bool(value: Any) -> bool:
    value = unwrap(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)


def _int(value: Any, default: int = 0) -> int:
    value = unwrap(value)
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_actions(actions: Iterable[Any] | None) -> list[dict]:
    """Convert the flat ``[key, label, ...]`` D-Bus array into records."""
    if not isinstance(actions, (list, tuple)):
        return []
    items = list(actions)
    result: list[dict] = []
    seen: set[str] = set()
    for index in range(0, len(items) - 1, 2):
        key = _clean_text(items[index], 64, single_line=True)
        label = _clean_text(items[index + 1], 120, single_line=True)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append({"key": key, "label": label or key})
        if len(result) >= MAX_ACTIONS:
            break
    return result


def parse_image_path(value: Any) -> str:
    text = _clean_text(value, 1024, single_line=True)
    if not text:
        return ""
    if text.startswith("file://"):
        parsed = urlparse(text)
        return unquote(parsed.path or "")
    return text


def png_bytes_from_image_data(image_data: Any) -> bytes | None:
    """Encode the freedesktop image-data hint as a PNG using only stdlib.

    Expected tuple: ``(width, height, rowstride, has_alpha, bits_per_sample,
    n_channels, data)``. Supports the common 8-bit RGB/RGBA representation.
    """
    if not isinstance(image_data, (list, tuple)) or len(image_data) < 7:
        return None
    width = _int(image_data[0])
    height = _int(image_data[1])
    rowstride = _int(image_data[2])
    has_alpha = _bool(image_data[3])
    bits = _int(image_data[4], 8)
    channels = _int(image_data[5])
    raw = unwrap(image_data[6])
    if isinstance(raw, str):
        try:
            raw = base64.b64decode(raw)
        except Exception:  # noqa: BLE001 - malformed hint
            return None
    if isinstance(raw, (list, tuple)):
        try:
            raw = bytes(int(item) & 0xFF for item in raw)
        except (TypeError, ValueError):
            return None
    if not isinstance(raw, (bytes, bytearray)):
        return None
    if width <= 0 or height <= 0 or width > 8192 or height > 8192:
        return None
    if width * height > 16_000_000:
        return None
    if bits != 8 or channels not in (3, 4):
        return None
    if rowstride <= 0:
        rowstride = width * channels
    if len(raw) < rowstride * height:
        return None
    alpha = channels == 4
    color_type = 6 if alpha else 2
    rows: list[bytes] = []
    for y in range(height):
        row = bytes(raw[y * rowstride : y * rowstride + width * channels])
        if channels == 4 and not alpha:
            rgb = bytearray()
            for x in range(width):
                rgb.extend(row[x * 4 : x * 4 + 3])
            row = bytes(rgb)
        rows.append(b"\x00" + row)
    scanlines = b"".join(rows)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(scanlines, 6))
        + chunk(b"IEND", b"")
    )


def save_image_data(image_data: Any, dest: Path) -> str:
    png = png_bytes_from_image_data(image_data)
    if png is None or len(png) > MAX_ICON_BYTES:
        return ""
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(png)
    except OSError:
        return ""
    return str(dest)


def extract_hints(hints: Any) -> dict:
    raw = unwrap(hints)
    if not isinstance(raw, dict):
        raw = {}
    urgency = _int(raw.get("urgency"), 1)
    urgency = max(0, min(2, urgency))
    image_path = parse_image_path(
        raw.get("image-path") or raw.get("image_path") or ""
    )
    image_data = raw.get("image-data") or raw.get("image_data")
    progress = None
    if "value" in raw:
        try:
            number = float(unwrap(raw.get("value")))
            if 0.0 <= number <= 100.0:
                progress = number
        except (TypeError, ValueError):
            progress = None
    return {
        "urgency": urgency,
        "category": _clean_text(raw.get("category") or "", 80, single_line=True),
        "desktop_entry": _clean_text(
            raw.get("desktop-entry") or raw.get("desktop_entry") or "",
            160,
            single_line=True,
        ),
        "image_path": image_path,
        "image_data": image_data,
        "resident": _bool(raw.get("resident", False)),
        "transient": _bool(raw.get("transient", False)),
        "progress": progress,
    }


def _timeout_for(expire_timeout: int, urgency: int, dnd: bool) -> int:
    del dnd  # DND suppresses popups; expiry deadlines are held by the daemon
    if urgency >= 2:
        return 0
    if expire_timeout == 0:
        return 0
    if expire_timeout < 0:
        return DEFAULT_TIMEOUT_MS
    return max(500, min(120000, int(expire_timeout)))


class NotificationStore:
    """Notification history + DND persisted as JSON."""

    def __init__(self, state_path: Path | str | None = None):
        self.state_path = Path(state_path) if state_path else default_state_path()
        self.images_dir = default_images_dir(self.state_path)
        self.dnd = False
        self.notifications: list[dict] = []
        self.active_ids: set[int] = set()
        self._next_id = 1
        self.load()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def load(self) -> None:
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        self.dnd = bool(payload.get("dnd"))
        records: list[dict] = []
        for item in payload.get("notifications") or []:
            if not isinstance(item, dict):
                continue
            record = self._sanitize_record(item)
            if record is not None:
                records.append(record)
        self.notifications = records[:MAX_HISTORY]
        highest = max((int(item.get("id") or 0) for item in records), default=0)
        self._next_id = max(_int(payload.get("next_id"), 1), highest + 1)
        # Active notifications do not survive a daemon restart as popups.
        self.active_ids.clear()

    def _sanitize_record(self, item: dict) -> dict | None:
        try:
            cid = int(item.get("id"))
        except (TypeError, ValueError):
            return None
        if cid <= 0:
            return None
        actions = []
        for action in item.get("actions") or []:
            if not isinstance(action, dict):
                continue
            key = _clean_text(action.get("key"), 64, single_line=True)
            label = _clean_text(action.get("label"), 120, single_line=True)
            if key:
                actions.append({"key": key, "label": label or key})
        return {
            "id": cid,
            "app_name": _clean_text(item.get("app_name"), MAX_APP_NAME, single_line=True)
            or "Application",
            "app_id": _clean_text(item.get("app_id"), 160, single_line=True),
            "app_icon": _clean_text(item.get("app_icon"), 512, single_line=True),
            "icon": _clean_text(item.get("icon"), 512, single_line=True),
            "summary": _clean_text(item.get("summary"), MAX_SUMMARY, single_line=True),
            "body": _clean_text(item.get("body"), MAX_BODY),
            "image_path": _clean_text(item.get("image_path"), 1024, single_line=True),
            "actions": actions[:MAX_ACTIONS],
            "urgency": max(0, min(2, _int(item.get("urgency"), 1))),
            "category": _clean_text(item.get("category"), 80, single_line=True),
            "desktop_entry": _clean_text(
                item.get("desktop_entry"), 160, single_line=True
            ),
            "resident": bool(item.get("resident")),
            "transient": bool(item.get("transient")),
            "progress": item.get("progress")
            if isinstance(item.get("progress"), (int, float))
            else None,
            "created_at": float(item.get("created_at") or time.time()),
            "updated_at": float(
                item.get("updated_at") or item.get("created_at") or time.time()
            ),
            "expire_timeout": max(
                0, min(120000, _int(item.get("expire_timeout"), DEFAULT_TIMEOUT_MS))
            ),
            "closed_reason": item.get("closed_reason"),
        }

    def save(self) -> None:
        payload = {
            "version": 1,
            "dnd": bool(self.dnd),
            "next_id": self._next_id,
            "notifications": self.notifications[:MAX_HISTORY],
        }
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.state_path.with_name(self.state_path.name + ".tmp")
            temp.write_text(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                + "\n",
                encoding="utf-8",
            )
            os.replace(temp, self.state_path)
        except OSError:
            pass

    # ------------------------------------------------------------------
    # Mutations
    # ------------------------------------------------------------------

    def _cleanup_image(self, previous: dict | None, current: dict) -> None:
        old_path = str((previous or {}).get("image_path") or "")
        new_path = str(current.get("image_path") or "")
        if not old_path or old_path == new_path:
            return
        try:
            old = Path(old_path).resolve()
            images = self.images_dir.resolve()
            if old.parent == images and old.is_file():
                old.unlink()
        except OSError:
            pass

    def add(
        self,
        *,
        app_name: str,
        replaces_id: int = 0,
        app_icon: str = "",
        summary: str = "",
        body: str = "",
        actions: Iterable[Any] | None = None,
        hints: Any = None,
        expire_timeout: int = -1,
        now: float | None = None,
    ) -> tuple[int, dict, bool]:
        timestamp = float(now if now is not None else time.time())
        info = extract_hints(hints)
        clean_actions = normalize_actions(actions)
        clean_app = _clean_text(app_name, MAX_APP_NAME, single_line=True) or "Application"
        clean_summary = _clean_text(summary, MAX_SUMMARY, single_line=True)
        clean_body = _clean_text(body, MAX_BODY)
        clean_app_icon = _clean_text(app_icon, 512, single_line=True)
        clean_desktop = info["desktop_entry"]
        clean_category = info["category"]
        image_path = info["image_path"]

        existing_by_id = {
            int(item.get("id")): index
            for index, item in enumerate(self.notifications)
        }
        target_id = _int(replaces_id, 0)
        replaced = target_id > 0 and target_id in existing_by_id
        if not replaced:
            target_id = self._next_id
            self._next_id += 1
        if info["image_data"] is not None:
            saved = save_image_data(
                info["image_data"], self.images_dir / f"{target_id}.png"
            )
            if saved:
                image_path = saved

        previous = (
            self.notifications[existing_by_id[target_id]] if replaced else None
        )
        record = {
            "id": target_id,
            "app_name": clean_app,
            "app_id": clean_app.lower(),
            "app_icon": clean_app_icon,
            "icon": clean_app_icon,
            "summary": clean_summary,
            "body": clean_body,
            "image_path": image_path,
            "actions": clean_actions,
            "urgency": info["urgency"],
            "category": clean_category,
            "desktop_entry": clean_desktop,
            "resident": info["resident"],
            "transient": info["transient"],
            "progress": info["progress"],
            "created_at": timestamp if previous is None else previous.get("created_at", timestamp),
            "updated_at": timestamp,
            "expire_timeout": _timeout_for(
                _int(expire_timeout, -1), info["urgency"], self.dnd
            ),
            "closed_reason": None,
        }
        self._cleanup_image(previous, record)
        if replaced:
            self.notifications.pop(existing_by_id[target_id])
        self.notifications.insert(0, record)
        if len(self.notifications) > MAX_HISTORY:
            for evicted in self.notifications[MAX_HISTORY:]:
                self._delete_image(evicted)
                self.active_ids.discard(int(evicted.get("id") or 0))
            del self.notifications[MAX_HISTORY:]
        self.active_ids.add(target_id)
        self.save()
        return target_id, copy.deepcopy(record), replaced

    def close(
        self, notification_id: int, reason: int = 3
    ) -> tuple[dict | None, bool]:
        """Deactivate a notification (expiry / app withdrawal), keeping history."""
        try:
            cid = int(notification_id)
        except (TypeError, ValueError):
            return None, False
        record = None
        for item in self.notifications:
            if int(item.get("id") or 0) == cid:
                record = copy.deepcopy(item)
                item["closed_reason"] = int(reason)
                break
        was_active = cid in self.active_ids
        if was_active:
            self.active_ids.discard(cid)
            self.save()
        return record, was_active

    def _delete_image(self, record: dict) -> None:
        path = str(record.get("image_path") or "")
        if not path:
            return
        try:
            candidate = Path(path).resolve()
            if candidate.parent == self.images_dir.resolve() and candidate.is_file():
                candidate.unlink()
        except OSError:
            pass

    def remove(self, notification_id: int) -> tuple[dict | None, bool]:
        """Remove a notification from history and active set."""
        try:
            cid = int(notification_id)
        except (TypeError, ValueError):
            return None, False
        was_active = cid in self.active_ids
        removed = None
        kept: list[dict] = []
        for item in self.notifications:
            if int(item.get("id") or 0) == cid:
                removed = copy.deepcopy(item)
                self._delete_image(item)
            else:
                kept.append(item)
        self.notifications = kept
        self.active_ids.discard(cid)
        if removed is not None:
            self.save()
        return removed, was_active

    def dismiss(self, notification_id: int, reason: int = 2) -> dict | None:
        del reason
        record, _active = self.remove(notification_id)
        return record

    def clear_all(self, reason: int = 2) -> list[int]:
        """Remove all history; return the ids that were still active."""
        del reason
        closed: list[int] = []
        for item in self.notifications:
            cid = int(item.get("id") or 0)
            if cid in self.active_ids:
                closed.append(cid)
            self._delete_image(item)
        self.notifications.clear()
        self.active_ids.clear()
        self.save()
        return closed

    def clear_history(self) -> None:
        self.clear_all()

    def set_dnd(self, enabled: bool) -> bool:
        value = bool(enabled)
        changed = value != self.dnd
        self.dnd = value
        if changed:
            self.save()
        return changed

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def get(self, notification_id: int) -> dict | None:
        try:
            cid = int(notification_id)
        except (TypeError, ValueError):
            return None
        for item in self.notifications:
            if int(item.get("id") or 0) == cid:
                return copy.deepcopy(item)
        return None

    def active_records(self) -> list[dict]:
        return [
            copy.deepcopy(item)
            for item in self.notifications
            if int(item.get("id") or 0) in self.active_ids
        ]

    def snapshot(self) -> dict:
        records = []
        for item in self.notifications:
            record = copy.deepcopy(item)
            record["active"] = int(item.get("id") or 0) in self.active_ids
            records.append(record)
        return {
            "dnd": bool(self.dnd),
            "notifications": records,
            "active_ids": sorted(self.active_ids),
        }



def notification_status_from_state(state: Any) -> dict:
    """Return the compact status used by the bar and control center."""
    if not isinstance(state, dict):
        state = {}
    notifications = state.get("notifications")
    if not isinstance(notifications, list):
        notifications = []
    count = len(notifications)
    dnd = bool(state.get("dnd"))
    return {
        "icon": "" if dnd else "",
        "count": count,
        "dnd": dnd,
        "tooltip": "Do Not Disturb" if dnd else f"{count} unread",
    }


def read_state_file(path: Path | str | None = None) -> dict:
    state_path = Path(path) if path else default_state_path()
    store = NotificationStore(state_path)
    return store.snapshot()


def read_notification_status(path: Path | str | None = None) -> dict:
    return notification_status_from_state(read_state_file(path))


def relative_time(timestamp: Any, now: float | None = None) -> str:
    try:
        value = float(timestamp)
    except (TypeError, ValueError):
        return ""
    current = float(now if now is not None else time.time())
    delta = max(0, int(current - value))
    if delta < 45:
        return "now"
    if delta < 3600:
        return f"{max(1, delta // 60)}m"
    if delta < 86400:
        return f"{delta // 3600}h"
    if delta < 7 * 86400:
        return f"{delta // 86400}d"
    return time.strftime("%b %d", time.localtime(value))


def group_by_app(notifications: Iterable[Any]) -> list[dict]:
    """Group history records by application while preserving freshness."""
    groups: list[dict] = []
    index: dict[str, dict] = {}
    for item in notifications or []:
        if not isinstance(item, dict):
            continue
        key = (
            str(item.get("desktop_entry") or "")
            or str(item.get("app_id") or "")
            or str(item.get("app_name") or "")
            or "Application"
        ).casefold()
        group = index.get(key)
        if group is None:
            group = {
                "key": key,
                "app_name": str(item.get("app_name") or "Application"),
                "app_icon": str(item.get("app_icon") or ""),
                "items": [],
            }
            index[key] = group
            groups.append(group)
        group["items"].append(item)
    return groups


def sanitize_notification_markup(text: str) -> str:
    """Strip common Pango markup tags for clients that use plain labels."""
    return re.sub(r"<[^>]+>", "", str(text or ""))


__all__ = [
    "APP_ID",
    "APP_NAME",
    "CAPABILITIES",
    "DAEMON_VERSION",
    "DBUS_NAME",
    "DBUS_PATH",
    "DEFAULT_TIMEOUT_MS",
    "MAX_HISTORY",
    "NotificationStore",
    "SPEC_VERSION",
    "UI_BUS_NAME",
    "UI_INTERFACE",
    "UI_PATH",
    "default_images_dir",
    "default_state_dir",
    "default_state_path",
    "extract_hints",
    "group_by_app",
    "normalize_actions",
    "notification_status_from_state",
    "parse_image_path",
    "png_bytes_from_image_data",
    "read_notification_status",
    "read_state_file",
    "relative_time",
    "save_image_data",
    "unwrap",
]
