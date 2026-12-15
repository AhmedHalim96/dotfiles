#!/usr/bin/env python3
"""Bridge the logind Lock signal to gtklock.

Mango's keybind launches gtklock directly. The Eww lock button and anything
else that calls ``loginctl lock-session`` only send the logind ``Lock`` signal,
so this small user service listens on the system bus and starts the same
gtklock instance (with the generated Peel config) for the current session.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

SIGNAL_INTERFACE = "org.freedesktop.login1.Session"
SIGNAL_MEMBER = "Lock"
LOCK_CONFIG = Path.home() / ".config/gtklock/config.ini"
DEBOUNCE_SECONDS = 3.0


def log(message: str) -> None:
    print(f"peel-lock: {message}", file=sys.stderr, flush=True)


def session_path(session_id: str) -> str:
    """Encode a logind session id the way logind exposes it on the bus."""
    encoded = "".join(f"_{byte:02x}" for byte in session_id.encode("utf-8"))
    return f"/org/freedesktop/login1/session/{encoded}"


def current_session_id() -> str:
    value = (os.environ.get("XDG_SESSION_ID") or "").strip()
    if value and value != "auto":
        return value
    loginctl = shutil.which("loginctl")
    if not loginctl:
        return ""
    try:
        result = subprocess.run(
            [loginctl, "show-session", "self", "-p", "Id", "--value"],
            capture_output=True,
            text=True,
            timeout=6,
        )
    except (OSError, subprocess.TimeoutExpired):
        result = None
    if result is not None and result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()

    # A systemd user service does not inherit XDG_SESSION_ID, and "self" is
    # not resolvable from the user manager. Pick the graphical user session
    # belonging to this UID instead.
    try:
        listing = subprocess.run(
            [loginctl, "list-sessions", "--no-legend"],
            capture_output=True,
            text=True,
            timeout=6,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if listing.returncode != 0:
        return ""
    candidates: list[str] = []
    for line in listing.stdout.splitlines():
        fields = line.split()
        if len(fields) < 6:
            continue
        session, uid, _user, _seat, _leader, session_class = fields[:6]
        if uid == str(os.getuid()) and session_class == "user":
            candidates.append(session)
    return candidates[0] if candidates else ""


def process_running(name: str) -> bool:
    try:
        return (
            subprocess.run(
                ["pgrep", "-x", name],
                capture_output=True,
                timeout=4,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def launch_gtklock() -> bool:
    if process_running("gtklock"):
        log("gtklock is already running; ignoring Lock")
        return False
    gtklock = shutil.which("gtklock")
    if not gtklock:
        log("gtklock is not installed")
        return False
    command = [gtklock]
    if LOCK_CONFIG.is_file():
        command.extend(["--config", str(LOCK_CONFIG)])
    try:
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
    except OSError as exc:
        log(f"could not start gtklock: {exc}")
        return False
    log("started gtklock")
    return True


def monitor() -> int:
    dbus_monitor = shutil.which("dbus-monitor")
    if not dbus_monitor:
        log("dbus-monitor is not installed")
        return 1

    session_id = current_session_id()
    expected = session_path(session_id) if session_id else ""
    match = (
        f"type='signal',interface='{SIGNAL_INTERFACE}',"
        f"member='{SIGNAL_MEMBER}'"
    )
    log(f"watching {SIGNAL_MEMBER} for {expected or 'any session'}")
    last_launch = 0.0

    while True:
        try:
            process = subprocess.Popen(
                [dbus_monitor, "--system", match],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            log(f"could not start dbus-monitor: {exc}")
            return 1

        try:
            assert process.stdout is not None
            for line in process.stdout:
                if not line.startswith("signal ") or f"member={SIGNAL_MEMBER}" not in line:
                    continue
                match = re.search(r"path=([^;]+)", line)
                path = match.group(1) if match else ""
                if expected and path != expected:
                    continue
                now = time.monotonic()
                if now - last_launch < DEBOUNCE_SECONDS:
                    continue
                last_launch = now
                launch_gtklock()
        except KeyboardInterrupt:
            return 0
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
        log("dbus-monitor exited; retrying in 2s")
        time.sleep(2)


def main() -> int:
    try:
        return monitor()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
