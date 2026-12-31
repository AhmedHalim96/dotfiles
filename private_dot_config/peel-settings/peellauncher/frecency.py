"""Persistent launch history for Peel Launcher's frecency ranking."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path


def default_history_path(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    home = Path(env.get("HOME") or Path.home()).expanduser()
    state_home = Path(
        env.get("XDG_STATE_HOME") or (home / ".local" / "state")
    ).expanduser()
    return state_home / "peel-launcher" / "history.json"


def configured_history_path(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    override = str(env.get("PEEL_LAUNCHER_HISTORY") or "").strip()
    if override:
        return Path(override).expanduser()
    return default_history_path(env)


def load_history(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, dict[str, float]] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        try:
            count = max(0, int(value.get("count", 0)))
            last = float(value.get("last", 0.0))
        except (TypeError, ValueError):
            continue
        if count > 0:
            clean[key] = {"count": count, "last": last}
    return clean


def save_history(path: Path, history: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(history, indent=2, sort_keys=True) + "\n"
    fd, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def clear_history(path: Path) -> None:
    """Remove the stored launch history if it exists."""
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def record_launch(
    path: Path, desktop_id: str, now: float | None = None
) -> dict:
    history = load_history(path)
    timestamp = time.time() if now is None else float(now)
    previous = history.get(desktop_id) or {}
    history[desktop_id] = {
        "count": int(previous.get("count", 0)) + 1,
        "last": timestamp,
    }
    # Keep the history bounded so stale entries do not grow forever.
    if len(history) > 500:
        ordered = sorted(
            history.items(),
            key=lambda item: (-float(item[1].get("last", 0)), item[0]),
        )[:500]
        history = dict(ordered)
    save_history(path, history)
    return history
