"""MPRIS player metadata, controls and album-art cache probes."""

from __future__ import annotations

import hashlib
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .common import empty_mpris, run_command
from .constants import (
    ART_CACHE_DIR,
    ART_FAILURE_TTL,
    DEFAULT_PLAYER_ICON,
    IGNORED_PLAYERS,
    MAX_ART_BYTES,
    MPRIS_FORMAT,
    PLAYER_ICONS,
    _ART_FAILURES,
)


def player_icon(player_name: str) -> str:
    base = player_name.split(".", 1)[0].lower()
    return PLAYER_ICONS.get(base, DEFAULT_PLAYER_ICON)


def player_label(player_name: str) -> str:
    base = player_name.split(".", 1)[0]
    return base.replace("_", " ").replace("-", " ").strip().title() or player_name


def format_track_time(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def parse_mpris_payload(text: str) -> dict | None:
    parts = text.rstrip("\n").split("\x1f")
    if len(parts) < 9:
        return None
    (
        status,
        title,
        artist,
        album,
        art_url,
        length_text,
        position_text,
        shuffle_text,
        loop,
    ) = parts[:9]

    def number(value: str) -> float:
        try:
            return float(value.strip())
        except ValueError:
            return 0.0

    length = number(length_text) / 1_000_000.0
    position = number(position_text) / 1_000_000.0
    return {
        "status": status.strip().lower() or "stopped",
        "title": " ".join(title.split()),
        "artist": " ".join(artist.split()),
        "album": " ".join(album.split()),
        "art_url": art_url.strip(),
        "length": max(0.0, length),
        "position": max(0.0, position),
        "shuffle": shuffle_text.strip().lower() == "true",
        "loop": (loop.strip() or "None"),
        "can_seek": length > 0,
    }


def art_to_path(url: str, fetch: bool = True) -> str:
    if not isinstance(url, str) or not url:
        return ""
    if url.startswith("file://"):
        parsed = urllib.parse.urlparse(url)
        path = urllib.parse.unquote(parsed.path)
        return path if Path(path).is_file() else ""
    if not url.startswith(("http://", "https://")):
        return url if Path(url).expanduser().is_file() else ""
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
    try:
        ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ""
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".img"):
        cached = ART_CACHE_DIR / f"{digest}{ext}"
        if cached.is_file() and cached.stat().st_size > 0:
            return str(cached)
    if not fetch:
        return ""
    now = time.monotonic()
    if _ART_FAILURES.get(url, 0.0) > now:
        return ""
    try:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
                )
            },
        )
        with urllib.request.urlopen(request, timeout=4) as response:
            content_type = (response.headers.get_content_type() or "").lower()
            data = response.read(MAX_ART_BYTES + 1)
        if not data or len(data) > MAX_ART_BYTES:
            raise ValueError("empty or oversized artwork")
        ext = {
            "image/jpeg": ".jpg",
            "image/jpg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp",
            "image/gif": ".gif",
            "image/bmp": ".bmp",
        }.get(content_type, ".img")
        destination = ART_CACHE_DIR / f"{digest}{ext}"
        temporary = destination.with_name(f"{destination.name}.{time.time_ns()}.tmp")
        temporary.write_bytes(data)
        temporary.replace(destination)
        return str(destination)
    except Exception:
        _ART_FAILURES[url] = time.monotonic() + ART_FAILURE_TTL
        return ""


def read_mpris(selected_player: str | None = None, fetch_art: bool = False) -> dict:
    if shutil.which("playerctl") is None:
        return empty_mpris()
    raw_players = run_command(["playerctl", "-l"], timeout=1.2)
    names = [
        name.strip()
        for name in raw_players.splitlines()
        if name.strip() and name.strip() not in IGNORED_PLAYERS
    ]
    if not names:
        return empty_mpris()
    entries: list[dict] = []
    for name in names[:16]:
        parsed = parse_mpris_payload(
            run_command(
                ["playerctl", "--player", name, "metadata", "--format", MPRIS_FORMAT],
                timeout=1.2,
            )
        )
        if parsed is None:
            parsed = {
                "status": "stopped",
                "title": "",
                "artist": "",
                "album": "",
                "art_url": "",
                "length": 0.0,
                "position": 0.0,
                "shuffle": False,
                "loop": "None",
                "can_seek": False,
            }
        if parsed["status"] == "stopped" and not parsed["title"]:
            continue
        parsed["player"] = name
        parsed["player_icon"] = player_icon(name)
        parsed["label"] = player_label(name)
        parsed["art"] = art_to_path(parsed.pop("art_url"), fetch=fetch_art)
        entries.append(parsed)
    if not entries:
        return empty_mpris()
    chosen = None
    if selected_player:
        chosen = next((item for item in entries if item["player"] == selected_player), None)
    if chosen is None:
        chosen = next(
            (item for item in entries if item["status"] == "playing"),
            entries[0],
        )
    selected_index = entries.index(chosen) + 1
    state = {
        "visible": True,
        "status": chosen["status"],
        "title": chosen["title"],
        "artist": chosen["artist"],
        "album": chosen["album"],
        "art": chosen["art"],
        "player": chosen["player"],
        "player_icon": chosen["player_icon"],
        "shuffle": chosen["shuffle"],
        "loop": chosen["loop"],
        "can_seek": chosen["can_seek"],
        "position": chosen["position"],
        "length": chosen["length"],
        "position_text": format_track_time(chosen["position"]),
        "length_text": format_track_time(chosen["length"]),
        "index": selected_index,
        "count": len(entries),
        "players": [
            {
                "index": index,
                "player": item["player"],
                "label": item["label"],
                "active": index == selected_index,
            }
            for index, item in enumerate(entries, start=1)
        ],
    }
    return state
