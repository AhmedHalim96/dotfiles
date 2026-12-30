"""Stdlib-only client for the warm Peel launcher service.

This module intentionally avoids importing GTK so ``peel launch`` can use it
on the fast path before falling back to the one-shot native launcher.
"""

from __future__ import annotations

import base64
import socket
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from . import protocol


@dataclass
class ServiceResult:
    """Outcome of one attempt to hand a launch request to the service.

    ``handled`` is true only when the service completed the request with a
    final launcher result (including expected launcher errors).  When false,
    the caller should use the one-shot launcher; if ``stdin_consumed`` is set,
    the captured bytes must be replayed because the service already read them.
    """

    handled: bool = False
    code: int = 1
    stdout: str = ""
    stderr: str = ""
    stdin_consumed: bool = False
    stdin_data: bytes | None = None


def _read_stdin(stdin: BinaryIO | None) -> bytes:
    stream = stdin
    if stream is None:
        stream = getattr(sys.stdin, "buffer", sys.stdin)
    data = stream.read()
    if isinstance(data, str):
        return data.encode("utf-8")
    return bytes(data or b"")


def call_service(
    argv: list[str],
    *,
    stdin: BinaryIO | None = None,
    path: Path | str | None = None,
    connect_timeout: float = 0.15,
    handshake_timeout: float = 1.0,
) -> ServiceResult:
    """Send one ``launch`` request to the socket service.

    The client only reads stdin when the service explicitly asks for dmenu
    input, so app-mode launches never consume a caller's stdin.  All socket
    and protocol failures are reported as an unhandled result so the caller
    can transparently fall back to the one-shot launcher.
    """
    socket_file = Path(path) if path is not None else protocol.socket_path()
    result = ServiceResult()
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connection.settimeout(connect_timeout)
        connection.connect(str(socket_file))
    except OSError:
        connection.close()
        return result

    try:
        connection.settimeout(handshake_timeout)
        protocol.send_message(
            connection, {"type": "launch", "argv": list(argv)}
        )
        while True:
            try:
                message = protocol.recv_message(connection)
            except (OSError, protocol.ProtocolError):
                return result
            if message is None:
                return result
            kind = message.get("type")
            if kind == "stdin":
                if result.stdin_consumed:
                    return result
                connection.settimeout(None)
                data = _read_stdin(stdin)
                result.stdin_consumed = True
                result.stdin_data = data
                try:
                    protocol.send_message(
                        connection,
                        {
                            "type": "stdin",
                            "data": base64.b64encode(data).decode("ascii"),
                        },
                    )
                except (OSError, protocol.ProtocolError):
                    return result
                connection.settimeout(handshake_timeout)
                continue
            if kind == "accepted":
                # The UI is now open; waiting for the user can take any time.
                connection.settimeout(None)
                continue
            if kind == "final":
                if message.get("service_error"):
                    if message.get("fallback"):
                        return result
                try:
                    code = int(message.get("code", 1))
                except (TypeError, ValueError):
                    return result
                stdout = message.get("stdout", "")
                stderr = message.get("stderr", "")
                result.handled = True
                result.code = code
                result.stdout = stdout if isinstance(stdout, str) else str(stdout)
                result.stderr = stderr if isinstance(stderr, str) else str(stderr)
                return result
            # Unknown intermediate frames are a protocol mismatch: fall back.
            return result
    finally:
        connection.close()
