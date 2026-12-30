"""Runtime launcher backend switch for ``peel launch``.

The wrapper reads ``launcher.backend`` from the live Peel settings at every
invocation. ``fuzzel`` forwards all arguments to the fuzzel binary, while
``peel`` hands requests to the warm launcher service over a Unix socket and
falls back to exec'ing the one-shot GTK4 launcher with the system Python (GTK
lives there) when the service is unavailable or stale. Both paths preserve
stdin/stdout and exit codes for dmenu pipelines.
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
SERVICE_ENV_OVERRIDES = (
    "PEEL_LAUNCHER_CONFIG",
    "PEEL_LAUNCHER_STYLE",
    "PEEL_LAUNCHER_HISTORY",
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


def service_enabled() -> bool:
    """Whether the warm service may answer this invocation.

    Per-invocation launcher config/history overrides only exist in the
    caller's environment, so those invocations fall back to the one-shot
    launcher to preserve their semantics.
    """
    if os.environ.get("PEEL_LAUNCHER_DISABLE_SERVICE"):
        return False
    return not any(os.environ.get(name) for name in SERVICE_ENV_OVERRIDES)


def _try_service(argv: list[str]):
    try:
        from peellauncher import client as launcher_client
    except Exception:  # noqa: BLE001 - stale editable installs omit the package
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        try:
            from peellauncher import client as launcher_client
        except Exception:  # noqa: BLE001 - older installs have no service
            return None
    try:
        return launcher_client.call_service(argv)
    except Exception:  # noqa: BLE001 - any failure falls back one-shot
        return None


def _write_service_result(outcome) -> int:
    if outcome.stdout:
        sys.stdout.write(outcome.stdout)
        sys.stdout.flush()
    if outcome.stderr:
        sys.stderr.write(outcome.stderr)
        sys.stderr.flush()
    return int(outcome.code)


def _run_with_stdin(command: list[str], env: dict[str, str], data: bytes) -> int:
    """Replay captured dmenu stdin into a one-shot fallback process."""
    import subprocess

    try:
        completed = subprocess.run(command, input=data, env=env)
    except FileNotFoundError:
        print(
            f"peel launch: {command[0]} was not found on PATH", file=sys.stderr
        )
        return 127
    except OSError as exc:
        print(f"peel launch: {exc}", file=sys.stderr)
        return 126
    code = int(completed.returncode)
    return 128 - code if code < 0 else code


def run_launch(
    argv: list[str] | None = None,
    settings_file: Path | str | None = None,
) -> int:
    env = os.environ.copy()
    args = list(argv or [])
    backend = current_backend(settings_file)
    replay_stdin: bytes | None = None
    if backend == "peel" and service_enabled():
        outcome = _try_service(args)
        if outcome is not None and outcome.handled:
            return _write_service_result(outcome)
        if outcome is not None and outcome.stdin_consumed:
            replay_stdin = outcome.stdin_data
    command = build_command(
        args, backend=backend, settings_file=settings_file
    )
    if backend == "peel":
        add_layer_shell_preload(env)
    if replay_stdin is not None:
        return _run_with_stdin(command, env, replay_stdin)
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
