"""Dock hover preview thumbnail capture, decoding and caching."""

from __future__ import annotations

import math
import shutil
import subprocess
import threading
import time

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import (  # noqa: E402
    Gdk,
    GdkPixbuf,
    GLib,
    Gtk,
    GtkLayerShell,
    Pango,
    PangoCairo,
)

from peelgen.dock_clients import (
    PREVIEW_CARD_MARGIN,
    PREVIEW_CONTROLS,
    PREVIEW_FOOTER_HEIGHT,
    PREVIEW_THUMB_GAP,
    PREVIEW_THUMB_PAD,
    client_window_id,
    dock_item_identity,
    merge_preview_clients,
    preview_card_size,
    preview_control_layout,
    preview_grid_layout,
)

from .config import log
from .render import rounded_rect, set_rgba
from .windows import create_layer_window


PREVIEW_REFRESH_MS = 800
THUMBNAIL_TTL = 8.0
THUMBNAIL_MAX_SIZE = (640, 400)
THUMBNAIL_CACHE_LIMIT = 64


class PreviewThumbnailsMixin:
    def _request_preview_thumbnails(self, force: bool = False) -> None:
        for client in list(self.preview_clients):
            self._ensure_preview_thumbnail(client, force=force)

    def _ensure_preview_thumbnail(self, client: dict, force: bool = False) -> None:
        cid = client_window_id(client)
        if not isinstance(cid, int):
            return
        foreign = str(client.get("foreign_toplevel_id") or "")
        cached = self.thumbnail_cache.get(cid)
        now = time.monotonic()
        unavailable = getattr(self, "preview_unavailable", set())
        if not force and cached and cached[0] == foreign and now - cached[1] < THUMBNAIL_TTL:
            self.preview_pixbufs[cid] = cached[2]
            if cached[2] is None:
                unavailable.add(cid)
            else:
                unavailable.discard(cid)
            return
        if client.get("minimized"):
            self.preview_pixbufs[cid] = None
            unavailable.discard(cid)
            return
        if not foreign or not shutil.which("grim"):
            self.preview_pixbufs[cid] = None
            unavailable.add(cid)
            return
        if cached and cached[0] == foreign:
            self.preview_pixbufs[cid] = cached[2]
            if cached[2] is None:
                unavailable.add(cid)
            else:
                unavailable.discard(cid)
        if cid in self.thumbnail_loading:
            return
        self._request_thumbnail(cid, foreign)

    def _request_thumbnail(self, client_id: int, foreign: str) -> None:
        if client_id in self.thumbnail_loading:
            return
        grim = shutil.which("grim")
        if not grim:
            return
        self.thumbnail_loading.add(client_id)

        def worker() -> None:
            data = None
            try:
                result = subprocess.run(
                    [
                        grim,
                        "-T",
                        foreign,
                        "-s",
                        "0.5",
                        "-t",
                        "jpeg",
                        "-q",
                        "80",
                        "-",
                    ],
                    capture_output=True,
                    timeout=8,
                )
                if result.returncode == 0 and result.stdout:
                    data = result.stdout
            except (OSError, subprocess.TimeoutExpired) as exc:
                log(f"window preview capture failed: {exc}")
            GLib.idle_add(self._finish_thumbnail, client_id, foreign, data)

        threading.Thread(target=worker, daemon=True).start()

    def _decode_thumbnail(self, data: bytes):
        try:
            loader = GdkPixbuf.PixbufLoader.new_with_type("jpeg")
            loader.write(data)
            loader.close()
            pixbuf = loader.get_pixbuf()
        except Exception:
            return None
        if pixbuf is None:
            return None
        width = pixbuf.get_width()
        height = pixbuf.get_height()
        if width <= 0 or height <= 0:
            return None
        max_w, max_h = THUMBNAIL_MAX_SIZE
        factor = min(1.0, max_w / float(width), max_h / float(height))
        if factor < 0.999:
            pixbuf = pixbuf.scale_simple(
                max(1, int(round(width * factor))),
                max(1, int(round(height * factor))),
                GdkPixbuf.InterpType.BILINEAR,
            )
        return pixbuf

    def _finish_thumbnail(
        self, client_id: int, foreign: str, data: bytes | None
    ) -> bool:
        self.thumbnail_loading.discard(client_id)
        pixbuf = self._decode_thumbnail(data) if data else None
        unavailable = getattr(self, "preview_unavailable", set())
        if pixbuf is None:
            unavailable.add(client_id)
        else:
            unavailable.discard(client_id)
        now = time.monotonic()
        self.thumbnail_cache[client_id] = (foreign, now, pixbuf)
        if len(self.thumbnail_cache) > THUMBNAIL_CACHE_LIMIT:
            ordered = sorted(
                self.thumbnail_cache.items(), key=lambda item: item[1][1]
            )
            for old_id, _entry in ordered[
                : len(self.thumbnail_cache) - THUMBNAIL_CACHE_LIMIT
            ]:
                self.thumbnail_cache.pop(old_id, None)
        if self.preview_win is not None and any(
            client_window_id(client) == client_id
            for client in self.preview_clients
        ):
            self.preview_pixbufs[client_id] = pixbuf
            self._queue_preview_draw()
        return False

    # ------------------------------------------------------------------
    # Cairo rendering
    # ------------------------------------------------------------------
