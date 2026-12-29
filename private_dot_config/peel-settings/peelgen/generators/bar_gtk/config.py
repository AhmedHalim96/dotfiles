"""GTK bar configuration JSON and output file names."""

from __future__ import annotations

import json

CONFIG_FILE = "config.json"
STYLE_FILE = "style.css"
SERVICE_NAME = "peel-bar.service"


def bar_config(settings: dict) -> str:
    data = {
        "version": 1,
        "colors": dict(settings["colors"]),
        "appearance": dict(settings["appearance"]),
        "modules": dict(settings["modules"]),
        "notifications": dict(
            settings.get("notifications") or {"backend": "gtk"}
        ),
        "monitors": [
            {
                "name": str(monitor.get("name") or ""),
                "id": monitor.get("id", 0),
                "layout": monitor.get("layout", {}),
            }
            for monitor in settings.get("monitors") or []
        ],
    }
    return json.dumps(data, indent=2) + "\n"
