"""eww process control: revisions, windows and bar supervision."""

from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import gen_config as gen

from .common import run

# ---------------------------------------------------------------------------
# eww
# ---------------------------------------------------------------------------


def eww_binary() -> str:
    return shutil.which("eww") or "eww"


def active_windows(eww: str) -> list[str]:
    try:
        result = run([eww, "active-windows"], timeout=6)
    except subprocess.TimeoutExpired:
        return []
    if result.returncode != 0:
        return []
    names = []
    for line in result.stdout.splitlines():
        if ": " in line:
            names.append(line.split(": ", 1)[1].strip())
    return names


def reload_eww(eww: str) -> subprocess.CompletedProcess:
    try:
        result = run([eww, "reload"])
    except subprocess.TimeoutExpired:
        result = subprocess.CompletedProcess([eww, "reload"], 1, "", "reload timed out")
    # eww sometimes returns EAGAIN while the daemon is busy recompiling SCSS.
    # The reload is normally applied anyway, so retry until the daemon answers.
    for _ in range(9):
        if result.returncode == 0:
            return result
        if "Resource temporarily unavailable" not in (result.stderr or ""):
            return result
        time.sleep(0.4)
        try:
            result = run([eww, "reload"])
        except subprocess.TimeoutExpired:
            result = subprocess.CompletedProcess([eww, "reload"], 1, "", "reload timed out")
    return result


def current_revision(eww: str) -> int | None:
    try:
        result = run([eww, "get", "eww_config_revision"], timeout=4)
    except subprocess.TimeoutExpired:
        return None
    if result.returncode != 0:
        return None
    try:
        return int(result.stdout.strip())
    except ValueError:
        return None


def wait_for_revision(eww: str, revision: int, timeout: float = 6.0) -> bool:
    """Confirm that eww actually loaded the generated files we just wrote."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if current_revision(eww) == revision:
            return True
        time.sleep(0.25)
    return False


def file_revision(config_dir: Path) -> int | None:
    import re

    try:
        text = (config_dir / gen.SETTINGS_FILE).read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"\(defvar eww_config_revision (\d+)\)", text)
    return int(match.group(1)) if match else None


def ping_eww(eww: str) -> bool:
    try:
        return run([eww, "ping"], timeout=4).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def ensure_daemon(eww: str) -> None:
    if ping_eww(eww):
        return
    try:
        run([eww, "daemon"], timeout=10)
    except subprocess.TimeoutExpired:
        pass
    for _ in range(50):
        if ping_eww(eww):
            return
        time.sleep(0.1)


def reopen_windows(eww: str, window_names: list[str]) -> None:
    if not window_names:
        return
    for _ in range(2):
        current = active_windows(eww)
        missing = [name for name in window_names if name not in current]
        if not missing:
            return
        for name in missing:
            try:
                run([eww, "open", name], timeout=6)
            except subprocess.TimeoutExpired:
                pass
            time.sleep(0.15)
        time.sleep(0.3)


# ---------------------------------------------------------------------------
# Bar supervision / apply lock
# ---------------------------------------------------------------------------

CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
LOCK_PATH = CACHE_DIR / "peel-settings" / "apply.lock"
EWW_UNIT = "eww-bar.service"
EWW_UNIT_PATH = Path.home() / ".config/systemd/user" / EWW_UNIT


def acquire_apply_lock(timeout: float = 180.0) -> int | None:
    """Serialize GUI applies and wallpaper syncs across processes."""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o644)
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(handle)
                return None
            time.sleep(0.2)


def release_apply_lock(handle: int | None) -> None:
    if handle is None:
        return
    try:
        fcntl.flock(handle, fcntl.LOCK_UN)
    finally:
        os.close(handle)


def eww_window_names(settings: dict) -> list[str]:
    names = [
        str(monitor.get("window") or "")
        for monitor in settings.get("monitors") or []
        if monitor.get("window")
    ]
    return names or ["bar_0", "bar_1"]


def wait_for_ping(eww: str, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ping_eww(eww):
            return True
        time.sleep(0.15)
    return False


def eww_config_compiles(
    eww: str, config_dir: Path, revision: int, timeout: float = 30.0
) -> tuple[bool, str]:
    """Compile the generated config in an isolated runtime, without touching the bar."""
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return True, ""
    root = Path(tempfile.mkdtemp(prefix="peel-eww-check-"))
    env = dict(os.environ)
    env["XDG_RUNTIME_DIR"] = str(root / "runtime")
    env["XDG_CACHE_HOME"] = str(root / "cache")
    Path(env["XDG_RUNTIME_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(env["XDG_CACHE_HOME"]).mkdir(parents=True, exist_ok=True)
    log_path = root / "eww.log"
    proc = None
    try:
        with log_path.open("w", encoding="utf-8") as handle:
            proc = subprocess.Popen(
                [eww, "--config", str(config_dir), "daemon", "--no-daemonize"],
                cwd=str(config_dir),
                env=env,
                stdout=handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                result = subprocess.run(
                    [eww, "--config", str(config_dir), "get", "eww_config_revision"],
                    capture_output=True,
                    text=True,
                    timeout=4,
                    env=env,
                )
            except subprocess.TimeoutExpired:
                result = None
            if (
                result is not None
                and result.returncode == 0
                and result.stdout.strip() == str(revision)
            ):
                return True, ""
            time.sleep(0.25)
        detail = log_path.read_text(encoding="utf-8", errors="replace").strip()
        lines = [line for line in detail.splitlines() if line.strip()]
        return False, lines[-1] if lines else "eww did not load the config"
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(root, ignore_errors=True)


def live_windows(eww: str) -> tuple[bool, list[str]]:
    """Return (daemon answered, window names); an IPC failure is not 'no windows'."""
    try:
        result = run([eww, "active-windows"], timeout=6)
    except subprocess.TimeoutExpired:
        return False, []
    if result.returncode != 0:
        return False, []
    names = []
    for line in result.stdout.splitlines():
        if ": " in line:
            names.append(line.split(": ", 1)[1].strip())
    return True, names


def wait_for_windows(
    eww: str, names: list[str], timeout: float = 8.0
) -> tuple[bool, list[str]]:
    deadline = time.monotonic() + timeout
    missing = list(names)
    while True:
        ok, active = live_windows(eww)
        if ok:
            missing = [name for name in names if name not in active]
            if not missing:
                return True, []
        if time.monotonic() >= deadline:
            return False, missing
        time.sleep(0.3)


def stop_bar(eww: str) -> bool:
    """Stop the live daemon before generated files change.

    eww watches its config directory and hot-reloads on every write. That
    reload rebuilds the windows and occasionally segfaults in the systray /
    dbusmenu path, so the bar must be down while the generated files are
    rewritten. Returns True when no daemon is left running.
    """
    systemctl = shutil.which("systemctl")
    if systemctl and EWW_UNIT_PATH.exists():
        try:
            result = run([systemctl, "--user", "stop", EWW_UNIT], timeout=25)
        except subprocess.TimeoutExpired:
            result = None
        if result is not None and result.returncode == 0:
            return not ping_eww(eww)
    try:
        run([eww, "kill"], timeout=8)
    except subprocess.TimeoutExpired:
        pass
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and ping_eww(eww):
        time.sleep(0.1)
    return not ping_eww(eww)


def restart_bar(
    eww: str,
    dirs: gen.TargetDirs,
    settings: dict,
    revision: int,
    preflight: bool = True,
) -> tuple[bool, str]:
    """Start eww through systemd and verify the revision and windows."""
    if preflight:
        compiled, detail = eww_config_compiles(eww, dirs.eww, revision)
        if not compiled:
            return False, detail

    windows = eww_window_names(settings)
    systemctl = shutil.which("systemctl")
    restarted = False
    if systemctl and EWW_UNIT_PATH.exists():
        try:
            result = run([systemctl, "--user", "restart", EWW_UNIT], timeout=35)
        except subprocess.TimeoutExpired:
            result = None
        if result is None or result.returncode != 0:
            run([systemctl, "--user", "reset-failed", EWW_UNIT], timeout=10)
            try:
                result = run([systemctl, "--user", "start", EWW_UNIT], timeout=35)
            except subprocess.TimeoutExpired:
                result = None
        restarted = result is not None and result.returncode == 0

    if not restarted:
        try:
            run([eww, "kill"], timeout=8)
        except subprocess.TimeoutExpired:
            pass
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and ping_eww(eww):
            time.sleep(0.1)
        subprocess.Popen(
            [eww, "--config", str(dirs.eww), "daemon", "--no-daemonize"],
            cwd=str(dirs.eww),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        if not wait_for_ping(eww, timeout=15.0):
            return False, "eww daemon did not start"

    if not wait_for_revision(eww, revision, timeout=15.0):
        return False, "eww did not load the generated config"

    ok, missing = wait_for_windows(eww, windows)
    if ok:
        return True, ""
    # Only reopen windows we are sure are missing; opening an already-open
    # window rebuilds it and can trip the same dbusmenu crash.
    try:
        run([eww, "open-many", *missing], timeout=8)
    except subprocess.TimeoutExpired:
        pass
    ok, missing = wait_for_windows(eww, windows, timeout=6.0)
    if ok:
        return True, ""
    return False, "windows did not open: " + ", ".join(missing)
