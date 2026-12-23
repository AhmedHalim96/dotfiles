"""Desktop session, Wayland and environment health checks."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

from ..common import run_tool, system_python
from ..context import _last_line
from ..models import CheckResult, _Context, _check
from .fonts import _configured_font_families


def _wayland_socket(home: Path) -> Path:
    del home
    runtime = Path(
        os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    )
    display = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
    candidate = Path(display)
    return candidate if candidate.is_absolute() else runtime / display

def _environment_checks(ctx: _Context) -> list[CheckResult]:
    results: list[CheckResult] = []
    socket_path = _wayland_socket(ctx.home)
    is_socket = False
    try:
        is_socket = stat.S_ISSOCK(socket_path.stat().st_mode)
    except OSError:
        is_socket = False
    if is_socket:
        results.append(
            _check(
                "environment.wayland",
                "environment",
                "Wayland session",
                f"Wayland socket {socket_path.name} is available",
                detail=str(socket_path),
            )
        )
    else:
        results.append(
            _check(
                "environment.wayland",
                "environment",
                "Wayland session",
                "Wayland socket was not found",
                "warn",
                detail=(
                    f"{socket_path}\nOnly needed while a graphical session "
                    "is running."
                ),
            )
        )

    mmsg = shutil.which("mmsg")
    if mmsg:
        if not is_socket:
            results.append(
                _check(
                    "environment.compositor",
                    "environment",
                    "Mango compositor",
                    "No Wayland socket to query",
                    "unknown",
                    detail=f"mmsg is installed at {mmsg}",
                )
            )
        else:
            result = run_tool([mmsg, "get", "focusing-client"], timeout=5)
            if result is None:
                results.append(
                    _check(
                        "environment.compositor",
                        "environment",
                        "Mango compositor",
                        "mmsg did not respond",
                        "unknown",
                        detail=mmsg,
                    )
                )
            elif result.returncode == 0:
                results.append(
                    _check(
                        "environment.compositor",
                        "environment",
                        "Mango compositor",
                        "mmsg can query the compositor",
                        detail=mmsg,
                    )
                )
            else:
                results.append(
                    _check(
                        "environment.compositor",
                        "environment",
                        "Mango compositor",
                        "mmsg could not query the compositor",
                        "warn",
                        detail=_last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}",
                    )
                )

    wf = shutil.which("wf-recorder")
    if wf:
        if not is_socket:
            results.append(
                _check(
                    "environment.recording_outputs",
                    "environment",
                    "Recording outputs",
                    "No Wayland socket to list outputs",
                    "unknown",
                    detail=wf,
                )
            )
        else:
            result = run_tool([wf, "-L"], timeout=6)
            if result is not None and result.returncode == 0:
                lines = [
                    line.strip()
                    for line in result.stdout.splitlines()
                    if line.strip()
                ]
                if lines:
                    results.append(
                        _check(
                            "environment.recording_outputs",
                            "environment",
                            "Recording outputs",
                            f"wf-recorder sees {len(lines)} output(s)",
                            detail="\n".join(lines[:12]),
                        )
                    )
                else:
                    results.append(
                        _check(
                            "environment.recording_outputs",
                            "environment",
                            "Recording outputs",
                            "wf-recorder sees no outputs",
                            "warn",
                        )
                    )
            else:
                detail = (
                    "wf-recorder -L timed out"
                    if result is None
                    else (
                        _last_line(result.stderr or result.stdout)
                        or f"exit {result.returncode}"
                    )
                )
                results.append(
                    _check(
                        "environment.recording_outputs",
                        "environment",
                        "Recording outputs",
                        "wf-recorder -L failed",
                        "warn",
                        detail=detail,
                    )
                )
    return results
