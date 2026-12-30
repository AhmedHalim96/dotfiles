"""Stdlib-only client/server protocol for the warm Peel launcher service.

The service listens on a private Unix socket in ``$XDG_RUNTIME_DIR/peel``.
Messages are length-prefixed JSON frames (4-byte big-endian length followed
by UTF-8 JSON).  Dmenu stdin is sent as base64 inside a second frame only
after the service confirms the request needs it, so app-mode launches never
touch stdin and the one-shot fallback can inherit it untouched.
"""

from __future__ import annotations

import json
import os
import socket
import struct
from pathlib import Path

MAX_FRAME_BYTES = 64 * 1024 * 1024


class ProtocolError(Exception):
    """Raised for malformed or unexpectedly large service frames."""


def runtime_dir() -> Path:
    override = os.environ.get("PEEL_LAUNCHER_RUNTIME_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg:
        return Path(xdg) / "peel"
    return Path("/tmp") / f"peel-{os.getuid()}"


def socket_path() -> Path:
    override = os.environ.get("PEEL_LAUNCHER_SOCKET", "").strip()
    if override:
        return Path(override).expanduser()
    return runtime_dir() / "launcher.sock"


def _recv_exact(sock: socket.socket, size: int) -> bytes | None:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def send_message(sock: socket.socket, payload: dict) -> None:
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_FRAME_BYTES:
        raise ProtocolError("service frame is too large")
    sock.sendall(struct.pack("!I", len(data)) + data)


def recv_message(sock: socket.socket) -> dict | None:
    header = _recv_exact(sock, 4)
    if header is None:
        return None
    (length,) = struct.unpack("!I", header)
    if length <= 0 or length > MAX_FRAME_BYTES:
        raise ProtocolError(f"invalid service frame length: {length}")
    data = _recv_exact(sock, length)
    if data is None:
        return None
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"invalid service frame: {exc}") from exc
    if not isinstance(payload, dict):
        raise ProtocolError("service frame must be a JSON object")
    return payload
