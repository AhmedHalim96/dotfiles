import sys
import json
import time
import subprocess
from pathlib import Path

from peel.config import load_config

CACHE_DIR = Path.home() / ".cache" / "peel"
HISTORY_FILE = CACHE_DIR / "notify_history.json"
DEDUPE_WINDOW = 1.0  # Default when the generated config has no override

def send_notification(summary: str, body: str = "", urgency: str | None = None, app_name: str | None = None, icon: str | None = None):
    notify_cfg = load_config()["notify"]
    urgency = urgency or notify_cfg.get("default_urgency") or "normal"
    app_name = app_name or notify_cfg.get("default_app_name") or None
    icon = icon or notify_cfg.get("default_icon") or None
    dedupe_window = max(0.0, float(notify_cfg.get("dedupe_window", DEDUPE_WINDOW)))

    # If body is empty, treat summary as body and use a default title
    if not body:
        body = summary
        summary = app_name if app_name else "Peel"

    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    # Load history
    history = []
    if HISTORY_FILE.exists():
        try:
            history = json.loads(HISTORY_FILE.read_text())
        except json.JSONDecodeError:
            history = []
    if not isinstance(history, list):
        history = []

    current_time = time.time()
    history = [
        item for item in history
        if isinstance(item, dict)
        and current_time - item.get("time", 0) < dedupe_window
    ]

    # Deduplication check (checking summary, body, app_name, icon)
    for item in history:
        if (item.get("summary") == summary and
            item.get("body") == body and
            item.get("app_name") == app_name and
            item.get("icon") == icon):
            return  # Duplicate detected within window; drop

    if subprocess.run(["which", "notify-send"], capture_output=True).returncode != 0:
        print("Error: 'notify-send' is not installed.", file=sys.stderr)
        return

    # Construct notify-send command
    cmd = ["notify-send", "--urgency", urgency]
    if app_name:
        cmd.extend(["--app-name", app_name])
    if icon:
        cmd.extend(["--icon", icon])

    cmd.append(summary)
    if body and body != summary:
        cmd.append(body)

    subprocess.run(cmd, check=False)

    # Record notification
    history.append({
        "summary": summary,
        "body": body,
        "app_name": app_name,
        "icon": icon,
        "time": current_time
    })
    HISTORY_FILE.write_text(json.dumps(history, indent=2))
