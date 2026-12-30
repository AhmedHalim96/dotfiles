"""Persistent warm launcher service and Unix-socket transport.

The service keeps the Python/GTK process, stylesheet, application index and
icon cache warm so ``peel launch`` only has to hand a request over a local
socket and let an already-built layer-shell window be shown.  Every failure
falls back to the existing one-shot launcher path in ``peel launch``.
"""

from __future__ import annotations

import base64
import binascii
import fcntl
import os
import signal
import socket
import sys
import threading
from pathlib import Path

from . import options as launcher_options
from . import protocol


class AlreadyRunning(Exception):
    """Raised when another service already owns the Unix socket."""


def _socket_alive(path: Path) -> bool:
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.settimeout(0.15)
        probe.connect(str(path))
    except OSError:
        return False
    else:
        return True
    finally:
        probe.close()


def request_needs_stdin(argv: list[str]) -> bool:
    """Resolve options just enough to know whether dmenu stdin must be sent."""
    try:
        cli = launcher_options.parse_args(list(argv))
        if cli.show_help or cli.show_version or cli.check_config:
            return False
        from . import ui

        config, _style_path, _ok = ui.load_launcher_config()
        _config, effective = launcher_options.resolve_launcher_options(
            config, cli
        )
    except Exception:  # noqa: BLE001 - the UI handler reports real errors
        return False
    return effective.mode == "dmenu" and not effective.prompt_only


class LauncherServer:
    """Accept launch requests on a private Unix socket in a worker thread."""

    def __init__(self, app, path: Path | str | None = None):
        self.app = app
        self.path = Path(path) if path is not None else protocol.socket_path()
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._owns_path = False
        self._path_identity: tuple[int, int] | None = None

    def _lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    def _unlink_owned_path(self) -> None:
        if not self._owns_path:
            return
        self._owns_path = False
        identity = self._path_identity
        self._path_identity = None
        try:
            stat = self.path.stat()
        except OSError:
            return
        if identity is not None and (stat.st_dev, stat.st_ino) != identity:
            # Another service replaced the socket path; never remove its socket.
            return
        try:
            self.path.unlink()
        except OSError:
            pass

    def start(self) -> None:
        if self._socket is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_path = self._lock_path()
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        listener: socket.socket | None = None
        try:
            # Serialize stale-socket cleanup and bind so two services starting
            # concurrently cannot unlink each other's socket during startup.
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            if self.path.exists():
                if _socket_alive(self.path):
                    raise AlreadyRunning(str(self.path))
                try:
                    self.path.unlink()
                except OSError:
                    pass
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                listener.bind(str(self.path))
                self._owns_path = True
                stat = self.path.stat()
                self._path_identity = (stat.st_dev, stat.st_ino)
                os.chmod(self.path, 0o600)
                listener.listen(16)
                listener.settimeout(0.5)
            except OSError:
                listener.close()
                listener = None
                self._unlink_owned_path()
                raise
        finally:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)
        assert listener is not None
        self._socket = listener
        self._thread = threading.Thread(
            target=self._accept_loop, name="peel-launcher-socket", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        listener = self._socket
        self._socket = None
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        self._unlink_owned_path()

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            listener = self._socket
            if listener is None:
                return
            try:
                connection, _address = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(
                target=self._handle_connection,
                args=(connection,),
                name="peel-launcher-request",
                daemon=True,
            ).start()

    def _handle_connection(self, connection: socket.socket) -> None:
        with connection:
            try:
                connection.settimeout(None)
                request = protocol.recv_message(connection)
                if request is None:
                    return
                if request.get("type") != "launch":
                    protocol.send_message(
                        connection,
                        {
                            "type": "final",
                            "code": 1,
                            "stdout": "",
                            "stderr": "peel-launcher: invalid service request\n",
                            "service_error": True,
                            "fallback": True,
                        },
                    )
                    return
                raw_argv = request.get("argv")
                if not isinstance(raw_argv, list) or not all(
                    isinstance(item, str) for item in raw_argv
                ):
                    protocol.send_message(
                        connection,
                        {
                            "type": "final",
                            "code": 1,
                            "stdout": "",
                            "stderr": "peel-launcher: invalid service arguments\n",
                            "service_error": True,
                            "fallback": True,
                        },
                    )
                    return
                argv = list(raw_argv)
                stdin_data = b""
                if request_needs_stdin(argv):
                    protocol.send_message(connection, {"type": "stdin"})
                    stdin_frame = protocol.recv_message(connection)
                    if (
                        stdin_frame is None
                        or stdin_frame.get("type") != "stdin"
                        or not isinstance(stdin_frame.get("data"), str)
                    ):
                        return
                    try:
                        stdin_data = base64.b64decode(
                            stdin_frame["data"], validate=True
                        )
                    except (binascii.Error, ValueError):
                        return
                finished = threading.Event()
                result: dict = {}

                def respond(payload: dict) -> None:
                    if finished.is_set():
                        return
                    result.update(payload)
                    finished.set()

                if not self.app.dispatch_service_request(
                    argv, stdin_data, respond
                ):
                    respond(
                        {
                            "type": "final",
                            "code": 1,
                            "stdout": "",
                            "stderr": "peel-launcher: service is not ready\n",
                            "service_error": True,
                            "fallback": True,
                        }
                    )
                else:
                    # Let the client stop using a short handshake timeout
                    # before the UI waits indefinitely for the user.
                    protocol.send_message(connection, {"type": "accepted"})
                finished.wait()
                protocol.send_message(
                    connection, {"type": "final", **result}
                )
            except (OSError, protocol.ProtocolError):
                return
            except Exception as exc:  # noqa: BLE001 - keep the service alive
                try:
                    protocol.send_message(
                        connection,
                        {
                            "type": "final",
                            "code": 1,
                            "stdout": "",
                            "stderr": f"peel-launcher: service error: {exc}\n",
                            "service_error": True,
                            "fallback": True,
                        },
                    )
                except OSError:
                    pass


def service_main(argv: list[str] | None = None) -> int:
    """Run the persistent launcher process until it is terminated."""
    del argv  # the service is configured through the generated config files
    from . import ui

    try:
        config, style_path, _ok = ui.load_launcher_config()
        cli = launcher_options.parse_args([])
        config, opts = launcher_options.resolve_launcher_options(config, cli)
    except launcher_options.UsageError as exc:
        print(str(exc).removeprefix("error: "), file=sys.stderr)
        return 1
    if not ui.Gtk4LayerShell.is_supported():
        print("peel-launcher: layer shell is not supported", file=sys.stderr)
        return 1
    if ui.Gdk.Display.get_default() is None:
        print("peel-launcher: no Wayland display", file=sys.stderr)
        return 1

    app = ui.LauncherApplication(
        config, style_path, opts, [], service_mode=True
    )
    server = LauncherServer(app)
    app.service_server = server

    def _quit(_signum=None):
        app.quit()
        return False

    GLib = ui.GLib
    for signum in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, _quit)
    try:
        return int(app.run([sys.argv[0]]))
    finally:
        server.stop()
