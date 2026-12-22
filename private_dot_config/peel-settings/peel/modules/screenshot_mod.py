from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
import json

from peel.config import DEFAULTS as PEEL_DEFAULTS, load_config as load_peel_config

DEFAULTS: dict = PEEL_DEFAULTS["screenshot"]
SCREENSHOT_FORMATS = ("png", "jpg", "webp")
APP_NAME = "Screenshot"
ICON_NAME = "camera-photo"
_wl_copy_proc: subprocess.Popen | None = None


def load_config() -> dict:
    cfg = dict(load_peel_config()["screenshot"])
    if cfg.get("format") not in SCREENSHOT_FORMATS:
        cfg["format"] = "png"
    return cfg

def tool(cfg: dict, key: str, **tokens: str) -> list[str]:
    template: str = cfg[key]
    for k, v in tokens.items():
        template = template.replace("{" + k + "}", v)
    return shlex.split(template)

def run(*cmd: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=check, capture_output=capture, text=True)

def notify(cfg: dict, summary: str, body: str = "", icon: str = "") -> None:
    icon = icon or ICON_NAME
    template: str = cfg.get("notify_cmd", "notify-send --app-name {app} --urgency normal --icon {icon}")
    for tok in ("{summary}", "{body}"):
        template = template.replace(tok, "").strip()
    base_cmd = shlex.split(template.replace("{app}", APP_NAME).replace("{icon}", icon))
    cmd = base_cmd + [summary]
    if body:
        cmd += [body]
    try:
        subprocess.run(cmd, timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

def copy_to_clipboard(cfg: dict, filepath: Path) -> None:
    global _wl_copy_proc
    if _wl_copy_proc and _wl_copy_proc.poll() is None:
        _wl_copy_proc.terminate()

    paste_once_flag = cfg.get("clipboard_paste_once_flag", "--paste-once").strip()
    try:
        base_cmd = tool(cfg, "clipboard_copy_cmd", mime="text/plain")
        if paste_once_flag:
            base_cmd = [base_cmd[0], paste_once_flag] + base_cmd[1:]
        subprocess.Popen(base_cmd, stdin=subprocess.PIPE).communicate(str(filepath).encode())
    except FileNotFoundError:
        pass

    time.sleep(0.1)

    try:
        img_cmd = tool(cfg, "clipboard_copy_cmd", mime="image/png")
        f = open(filepath, "rb")
        _wl_copy_proc = subprocess.Popen(img_cmd, stdin=f)
        f.close()
    except (FileNotFoundError, OSError):
        pass

def edit_file(cfg: dict, filepath: Path) -> bool:
    cmd = tool(cfg, "editor_cmd", input=str(filepath), output=str(filepath))
    mtime_before = filepath.stat().st_mtime if filepath.exists() else 0
    try:
        subprocess.run(cmd, check=False)
    except FileNotFoundError:
        return True

    if not cfg.get("editor_writes_output", True):
        return True

    mtime_after = filepath.stat().st_mtime if filepath.exists() else 0
    return mtime_after != mtime_before or mtime_before != 0

def convert_format(cfg: dict, src: Path, fmt: str) -> Path:
    if fmt == "png":
        return src
    dst = src.with_suffix(f".{fmt}")
    try:
        cmd = tool(cfg, "imagemagick_cmd", input=str(src), output=str(dst))
        run(*cmd)
        src.unlink()
    except (FileNotFoundError, subprocess.CalledProcessError):
        return src
    return dst

def make_filepath(cfg: dict, fmt: str = "png") -> Path:
    save_dir = Path(cfg.get("save_dir") or DEFAULTS["save_dir"]).expanduser()
    save_dir.mkdir(parents=True, exist_ok=True)
    return save_dir / f"{datetime.now():%Y%m%d_%H%M%S}.{fmt}"

def countdown(cfg: dict, seconds: int) -> None:
    for i in range(seconds, 0, -1):
        notify(cfg, f"Screenshot in {i}…")
        time.sleep(1)

def grim_cmd(cfg: dict, filepath: Path, monitor: str | None = None) -> list[str]:
    cmd = shlex.split(cfg["grim_cmd"])
    if monitor:
        cmd += ["-o", monitor]
    cmd += [str(filepath)]
    return cmd

def after_capture(filepath: Path, cfg: dict, opts: argparse.Namespace, summary: str) -> None:
    if cfg["edit"] and not opts.no_edit:
        saved = edit_file(cfg, filepath)
        if not saved:
            if filepath.exists():
                filepath.unlink()
            return

    filepath = convert_format(cfg, filepath, cfg.get("format", "png"))

    if cfg["clipboard"] and not opts.no_clipboard:
        copy_to_clipboard(cfg, filepath)

    if cfg["notify"] and not opts.no_notify:
        icon = str(filepath) if filepath.exists() else ICON_NAME
        notify(cfg, summary, str(filepath), icon=icon)

    if opts.no_save and filepath.exists():
        filepath.unlink()

class Wayfreeze:
    def __init__(self, cfg: dict):
        self._cmd = shlex.split(cfg.get("freeze_cmd", "wayfreeze"))
        self._fifo = None
        self._proc = None

    def __enter__(self):
        self._fifo = Path(tempfile.mktemp(suffix=".fifo"))
        os.mkfifo(self._fifo)
        self._proc = subprocess.Popen(
            self._cmd + ["--after-freeze-timeout", "100", "--after-freeze-cmd", f"echo > {self._fifo}"]
        )
        with open(self._fifo, "r") as fp:
            fp.read(1)
        return self

    def __exit__(self, *_):
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
        if self._fifo and self._fifo.exists():
            self._fifo.unlink()

def capture_fullscreen(filepath: Path, cfg: dict, opts: argparse.Namespace) -> None:
    run(*grim_cmd(cfg, filepath, opts.monitor))
    after_capture(filepath, cfg, opts, "Fullscreen screenshot")

def capture_region(filepath: Path, cfg: dict, opts: argparse.Namespace) -> None:
    region_cmd = shlex.split(cfg["region_cmd"])
    result = subprocess.run(region_cmd, capture_output=True, text=True)
    geometry = result.stdout.strip()
    if not geometry:
        sys.exit(1)
    run(*shlex.split(cfg["grim_cmd"]), "-g", geometry, str(filepath))
    after_capture(filepath, cfg, opts, "Region screenshot")

def capture_window(filepath: Path, cfg: dict, opts: argparse.Namespace) -> None:
    win_cmd = shlex.split(cfg["window_info_cmd"])
    result = subprocess.run(win_cmd, capture_output=True, text=True, check=True)
    client = json.loads(result.stdout)
    geometry = f"{client['x']},{client['y']} {client['width']}x{client['height']}"
    if not geometry.strip():
        sys.exit(1)
    run(*shlex.split(cfg["grim_cmd"]), "-g", geometry, str(filepath))
    after_capture(filepath, cfg, opts, "Window screenshot")

def capture_freeze(filepath: Path, cfg: dict, opts: argparse.Namespace) -> None:
    with Wayfreeze(cfg):
        run(*grim_cmd(cfg, filepath, opts.monitor))
    after_capture(filepath, cfg, opts, "Frozen fullscreen screenshot")

def capture_freeze_region(filepath: Path, cfg: dict, opts: argparse.Namespace) -> None:
    with Wayfreeze(cfg):
        region_cmd = shlex.split(cfg["region_cmd"])
        result = subprocess.run(region_cmd, capture_output=True, text=True)
        geometry = result.stdout.strip()
        if not geometry:
            sys.exit(1)
        run(*shlex.split(cfg["grim_cmd"]), "-g", geometry, str(filepath))
    after_capture(filepath, cfg, opts, "Frozen region screenshot")

def capture_annotate(filepath: Path, cfg: dict, opts: argparse.Namespace) -> None:
    run(*grim_cmd(cfg, filepath, opts.monitor))
    orig = cfg["edit"]
    cfg["edit"] = True
    after_capture(filepath, cfg, opts, "Annotated screenshot")
    cfg["edit"] = orig

MODES = {
    "fullscreen": capture_fullscreen,
    "region": capture_region,
    "window": capture_window,
    "freeze": capture_freeze,
    "freeze-region": capture_freeze_region,
    "annotate": capture_annotate,
}

def handle_screenshot(mode: str, monitor: str | None, delay: int | None, no_edit: bool, no_notify: bool, no_clipboard: bool, no_save: bool):
    cfg = load_config()
    if delay is not None:
        cfg["delay"] = delay

    opts = argparse.Namespace(
        monitor=monitor,
        no_edit=no_edit,
        no_notify=no_notify,
        no_clipboard=no_clipboard,
        no_save=no_save
    )

    if mode not in MODES:
        print(f"Error: Unknown screenshot mode '{mode}'.", file=sys.stderr)
        sys.exit(1)

    d = cfg.get("delay", 0)
    if d and d > 0:
        countdown(cfg, int(d))

    filepath = make_filepath(cfg, fmt="png")
    MODES[mode](filepath, cfg, opts)
