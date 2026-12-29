"""Runtime launcher backend switch for ``peel launch``.

The wrapper reads ``launcher.backend`` from the live Peel settings at every
invocation. ``fuzzel`` forwards all arguments to the fuzzel binary, while
``peel`` execs the GTK4 native launcher with the system Python (GTK lives
there). Keeping this a process replacement preserves stdin/stdout for dmenu
pipelines and works for both backends.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

DEFAULT_SETTINGS_FILE = (
    Path.home() / ".config" / "peel-settings" / "settings.json"
)
DEFAULT_LAUNCHER_CONFIG = (
    Path.home() / ".config" / "peel-launcher" / "config.json"
)
BACKENDS = ("fuzzel", "peel")
LAYER_SHELL_LIBRARIES = (
    Path("/usr/lib/libgtk4-layer-shell.so"),
    Path("/usr/lib64/libgtk4-layer-shell.so"),
)


def settings_path(override: Path | str | None = None) -> Path:
    if override is not None:
        return Path(override).expanduser()
    env = os.environ.get("PEEL_SETTINGS_FILE", "").strip()
    if env:
        return Path(env).expanduser()
    return DEFAULT_SETTINGS_FILE


def _load_json(path: Path) -> dict | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None


def _read_settings_backend(path: Path) -> str | None:
    raw = _load_json(path)
    if raw is None:
        return None
    launcher = raw.get("launcher")
    if not isinstance(launcher, dict):
        return None
    backend = launcher.get("backend")
    return backend if backend in BACKENDS else None


def _read_launcher_config_backend(path: Path) -> str | None:
    raw = _load_json(path)
    if raw is None:
        return None
    backend = raw.get("backend")
    return backend if backend in BACKENDS else None


def current_backend(override: str | Path | None = None) -> str:
    """Read the live backend, falling back to fuzzel for safe startup."""
    if override is not None:
        path = Path(override).expanduser()
        # An explicit path may be either settings.json or generated config.
        backend = _read_settings_backend(path)
        if backend is None:
            backend = _read_launcher_config_backend(path)
        return backend or "fuzzel"
    backend = _read_settings_backend(settings_path())
    if backend is not None:
        return backend
    backend = _read_launcher_config_backend(DEFAULT_LAUNCHER_CONFIG)
    return backend or "fuzzel"


def system_python() -> str:
    override = os.environ.get("PEEL_UI_PYTHON", "").strip()
    if override:
        return override
    candidate = Path("/usr/bin/python3")
    if candidate.is_file():
        return str(candidate)
    return shutil.which("python3") or sys.executable


def launcher_script() -> Path:
    override = os.environ.get("PEEL_LAUNCHER_SCRIPT", "").strip()
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[2] / "peel_launcher.py"


def build_command(
    argv: list[str] | None = None,
    backend: str | None = None,
    settings_file: Path | str | None = None,
) -> list[str]:
    args = list(argv or [])
    chosen = backend or current_backend(settings_file)
    if chosen == "peel":
        return [system_python(), str(launcher_script()), *args]
    return ["fuzzel", *args]


def add_layer_shell_preload(env: dict[str, str]) -> None:
    """Preload gtk4-layer-shell for the native launcher before exec.

    ``peel_launcher.py`` also handles this when invoked directly, but doing it
    here avoids one extra Python re-exec on the keybinding hot path.
    """
    if os.environ.get("PEEL_LAUNCHER_NO_PRELOAD"):
        return
    existing = env.get("LD_PRELOAD", "").strip()
    if "libgtk4-layer-shell" in existing:
        return
    for candidate in LAYER_SHELL_LIBRARIES:
        if candidate.is_file():
            env["LD_PRELOAD"] = (
                f"{existing}:{candidate}" if existing else str(candidate)
            )
            return


def run_launch(
    argv: list[str] | None = None,
    settings_file: Path | str | None = None,
) -> int:
    env = os.environ.copy()
    backend = current_backend(settings_file)
    command = build_command(
        argv, backend=backend, settings_file=settings_file
    )
    if backend == "peel":
        add_layer_shell_preload(env)
    try:
        os.execvpe(command[0], command, env)
    except FileNotFoundError:
        print(
            f"peel launch: {command[0]} was not found on PATH", file=sys.stderr
        )
        return 127
    except OSError as exc:
        print(f"peel launch: {exc}", file=sys.stderr)
        return 126
    return 0
