"""Dock client context data, desktop app tasks and context menus."""

from __future__ import annotations

import re
from typing import Any, Iterable

from .dock_entries import DesktopEntry, desktop_exec_argv, executable_basename
from .dock_clients_core import (
    _int_tags,
    client_display_tags,
    dock_window_snapshot,
)

def client_context_data(
    client: dict,
    *,
    icon: str,
    tag_indices: Iterable[int] | None,
    monitor_names: Iterable[str] | None,
    remembered_tags: Iterable[int] | None = None,
    entry: DesktopEntry | None = None,
    windows: Iterable[Any] | None = None,
    pinned: bool = False,
    from_preview: bool = False,
) -> dict:
    """Build the same snapshot the eww context menu used."""
    appid = str(client.get("appid") or "").strip() or "unknown"
    client_tags = set(
        client_display_tags(client, active_tags=None, remembered_tags=remembered_tags)
    )
    indices = _int_tags(tag_indices) or tuple(sorted(client_tags))
    tags = [{"n": index, "active": index in client_tags} for index in indices]

    names = [str(name) for name in (monitor_names or []) if str(name)]
    client_monitor = str(client.get("monitor") or "")
    if client_monitor and client_monitor not in names:
        names.append(client_monitor)
    monitors = [
        {"name": name, "active": name == client_monitor} for name in names
    ]
    grouped_windows = dock_window_snapshot(windows)

    return {
        "id": client.get("id"),
        "title": str(client.get("title") or "Untitled"),
        "appid": appid,
        "icon": str(icon or "application-x-executable"),
        "is_floating": bool(client.get("is_floating")),
        "is_maximized": bool(client.get("is_maximized")),
        "is_fullscreen": bool(client.get("is_fullscreen")),
        "is_global": bool(client.get("is_global")),
        "is_minimized": bool(client.get("is_minimized")),
        "tags": tags,
        "monitors": monitors,
        "windows": grouped_windows,
        "window_count": max(1, len(grouped_windows)),
        "pinned": bool(pinned),
        "from_preview": bool(from_preview),
        "app_tasks": app_context_tasks(client, entry),
    }


CHROMIUM_BROWSER_NAMES = {
    "chromium",
    "chromium-browser",
    "google-chrome",
    "google-chrome-stable",
    "chrome",
    "brave",
    "brave-browser",
    "thorium",
    "thorium-browser",
    "microsoft-edge",
    "microsoft-edge-stable",
    "msedge",
    "vivaldi",
    "vivaldi-stable",
    "opera",
    "opera-stable",
    "yandex-browser",
    "ungoogled-chromium",
}
FIREFOX_BROWSER_NAMES = {
    "floorp",
    "firefox",
    "firefox-esr",
    "librewolf",
    "waterfox",
    "zen",
    "zen-browser",
    "mullvad-browser",
    "tor-browser",
    "palemoon",
}
TERMINAL_NAMES = {
    "kitty",
    "alacritty",
    "foot",
    "footclient",
    "wezterm",
    "wezterm-gui",
    "konsole",
    "gnome-terminal",
    "gnome-terminal-server",
    "kgx",
    "xfce4-terminal",
    "tilix",
    "terminator",
    "urxvt",
    "rxvt",
    "st",
    "sakura",
    "qterminal",
    "lxterminal",
    "mate-terminal",
    "ghostty",
}
APP_TASK_LABELS = {
    "new-window": ("New Window", "Open a new window"),
    "new-tab": ("New Tab", "Open a new tab"),
    "new-private-window": ("New Private Window", "Open a new private window"),
    "new-incognito-window": ("New Incognito Window", "Open a new incognito window"),
    "new-document": ("New Document", "Open a new document"),
    "new-workspace": ("New Workspace", "Open a new workspace"),
}


def _identity_tokens(client: Any, entry: DesktopEntry | None) -> set[str]:
    tokens: set[str] = set()
    if isinstance(client, dict):
        appid = str(client.get("appid") or "").strip().casefold()
        if appid:
            tokens.add(appid)
    if entry is not None:
        desktop_id = str(getattr(entry, "id", "") or "").strip().casefold()
        if desktop_id:
            tokens.add(desktop_id)
            tokens.add(desktop_id.removesuffix(".desktop"))
        exec_line = str(getattr(entry, "exec", "") or "")
        executable = executable_basename(exec_line).casefold()
        if executable:
            tokens.add(executable)
        wm_class = str(getattr(entry, "startup_wm_class", "") or "").strip().casefold()
        if wm_class:
            tokens.add(wm_class)
    return {token for token in tokens if token}


def browser_family(client: Any, entry: DesktopEntry | None = None) -> str | None:
    tokens = _identity_tokens(client, entry)
    if tokens & CHROMIUM_BROWSER_NAMES:
        return "chromium"
    if tokens & FIREFOX_BROWSER_NAMES:
        return "firefox"
    for token in tokens:
        if token.startswith(
            (
                "chromium",
                "google-chrome",
                "brave",
                "thorium",
                "microsoft-edge",
                "vivaldi",
                "opera",
            )
        ):
            return "chromium"
        if token.startswith(("floorp", "firefox", "librewolf", "waterfox", "zen", "mullvad")):
            return "firefox"
    return None


def is_terminal_app(client: Any, entry: DesktopEntry | None = None) -> bool:
    tokens = _identity_tokens(client, entry)
    return bool(tokens & TERMINAL_NAMES)


def _canonical_task(action_id: str, action_name: str = "") -> str | None:
    raw_id = str(action_id or "").strip().casefold()
    normalized = re.sub(r"[^a-z0-9]", "", raw_id)
    name = str(action_name or "").strip().casefold()
    if normalized in ("newwindow", "newemptywindow", "newblankwindow"):
        return "new-window"
    if normalized in ("newtab", "newtabwindow"):
        return "new-tab"
    if normalized in (
        "newprivatewindow",
        "privatewindow",
        "newprivatebrowsingwindow",
    ):
        return "new-private-window"
    if normalized in ("newincognitowindow", "incognitowindow"):
        return "new-incognito-window"
    if normalized == "newdocument":
        return "new-document"
    if normalized in ("newworkspace", "newproject"):
        return "new-workspace"
    if "new window" in name or "new empty window" in name:
        return "new-window"
    if "new tab" in name:
        return "new-tab"
    if "incognito" in name and "window" in name:
        return "new-incognito-window"
    if "private" in name and "window" in name:
        return "new-private-window"
    if "new document" in name:
        return "new-document"
    return None


def _desktop_task_specs(entry: DesktopEntry | None) -> list[dict]:
    specs: list[dict] = []
    if entry is None:
        return specs
    seen: set[str] = set()
    for action in getattr(entry, "actions", ()) or ():
        action_id = str(getattr(action, "id", "") or "").strip()
        action_name = str(getattr(action, "name", "") or "")
        if not action_id:
            continue
        task = _canonical_task(action_id, action_name)
        if task is None or task in seen:
            continue
        seen.add(task)
        label, tooltip = APP_TASK_LABELS.get(task, (action_name or action_id, action_name or action_id))
        if "incognito" in action_name.casefold() and task == "new-private-window":
            label = "New Incognito Window"
            tooltip = "Open a new incognito window"
        specs.append(
            {
                "task": task,
                "label": label,
                "tooltip": tooltip,
                "action": "app-task",
                "argument": f"desktop:{action_id}",
            }
        )
    return specs


def app_context_tasks(client: dict, entry: DesktopEntry | None = None) -> list[dict]:
    """Build app-specific context-menu tasks (new window/tab/private/etc.)."""
    if not isinstance(client, dict):
        return []
    desktop_specs = _desktop_task_specs(entry)
    by_task = {spec["task"]: spec for spec in desktop_specs}
    family = browser_family(client, entry)
    terminal = is_terminal_app(client, entry)
    result: list[dict] = []
    used_arguments: set[str] = set()

    def add_builtin(task: str, label: str | None = None, tooltip: str | None = None) -> None:
        default_label, default_tooltip = APP_TASK_LABELS[task]
        spec = {
            "task": task,
            "label": label or default_label,
            "tooltip": tooltip or default_tooltip,
            "action": "app-task",
            "argument": f"builtin:{task}",
        }
        if spec["argument"] not in used_arguments:
            used_arguments.add(spec["argument"])
            result.append(spec)

    def add_spec(spec: dict, *, label: str | None = None, tooltip: str | None = None) -> None:
        item = dict(spec)
        if label:
            item["label"] = label
        if tooltip:
            item["tooltip"] = tooltip
        if item["argument"] not in used_arguments:
            used_arguments.add(item["argument"])
            result.append(item)

    if family:
        if "new-window" in by_task:
            add_spec(by_task["new-window"])
        else:
            add_builtin("new-window")
        if "new-tab" in by_task:
            add_spec(by_task["new-tab"])
        else:
            add_builtin("new-tab")
        private_spec = by_task.get("new-private-window") or by_task.get("new-incognito-window")
        if family == "chromium":
            private_label = "New Incognito Window"
            private_tooltip = "Open a new incognito window"
        else:
            private_label = "New Private Window"
            private_tooltip = "Open a new private window"
        if private_spec is not None:
            add_spec(
                private_spec,
                label=private_label,
                tooltip=private_tooltip,
            )
        else:
            add_builtin(
                "new-private-window",
                label=private_label,
                tooltip=private_tooltip,
            )
    elif terminal:
        if "new-window" in by_task:
            add_spec(by_task["new-window"])
        else:
            add_builtin("new-window")

    for task in (
        "new-window",
        "new-tab",
        "new-private-window",
        "new-incognito-window",
        "new-document",
        "new-workspace",
    ):
        spec = by_task.get(task)
        if spec is not None and spec["argument"] not in used_arguments:
            add_spec(spec)
    return result


def app_task_argv(
    client: dict,
    entry: DesktopEntry | None,
    argument: str,
) -> list[str]:
    """Resolve a context-menu app task argument to an argv list."""
    if not isinstance(argument, str):
        return []
    if argument.startswith("desktop:"):
        action_id = argument.split(":", 1)[1]
        if entry is not None:
            for action in getattr(entry, "actions", ()) or ():
                if str(getattr(action, "id", "")) == action_id:
                    return desktop_exec_argv(str(getattr(action, "exec", "") or ""))
        return []
    if not argument.startswith("builtin:"):
        return []
    task = argument.split(":", 1)[1]
    base: list[str] = []
    if entry is not None:
        base = desktop_exec_argv(str(getattr(entry, "exec", "") or ""))
    if not base:
        appid = str(client.get("appid") or "").strip() if isinstance(client, dict) else ""
        if not appid:
            return []
        base = [appid]
    family = browser_family(client, entry)
    if task == "new-window":
        if family:
            return [*base, "--new-window"]
        if is_terminal_app(client, entry):
            return base
        return []
    if task == "new-tab":
        if family:
            return [*base, "--new-tab"]
        return []
    if task == "new-private-window":
        if family == "firefox":
            return [*base, "--private-window"]
        if family == "chromium":
            return [*base, "--incognito"]
        return []
    return []


CLIENT_STATE_MENU = (
    ("maximize", "Maximize", "Maximize window", "is_maximized"),
    ("fullscreen", "Fullscreen", "Toggle fullscreen", "is_fullscreen"),
    ("minimize", "Minimize", "Minimize or restore window", "is_minimized"),
    None,
    ("float", "Floating", "Toggle floating", "is_floating"),
    ("global", "Global", "Toggle global", "is_global"),
)

CLIENT_ACTION_MENU = (
    ("copy", "Copy Window Title", "Copy window title to clipboard", False),
    ("close", "Close Window", "Close window", False),
    ("kill", "Force Kill Window", "Force kill window", True),
)


def client_context_menu_sections(data: dict) -> list[dict]:
    """Build vertical GTK menu sections and submenus from a client snapshot."""
    sections: list[dict] = []
    grouped_windows = [
        window
        for window in (data.get("windows") or [])
        if isinstance(window, dict)
        and isinstance(window.get("client_id", window.get("id")), int)
        and not isinstance(window.get("client_id", window.get("id")), bool)
    ]
    from_preview = bool(data.get("from_preview"))
    is_group = len(grouped_windows) > 1 and not from_preview

    task_sections: list[dict] = []
    for task in data.get("app_tasks") or []:
        if not isinstance(task, dict):
            continue
        label = str(task.get("label") or "").strip()
        if not label:
            continue
        task_sections.append(
            {
                "label": label,
                "tooltip": str(task.get("tooltip") or label),
                "action": "app-task",
                "argument": str(task.get("argument") or ""),
            }
        )
    if task_sections:
        sections.extend(task_sections)
        sections.append({"separator": True})

    pinned = bool(data.get("pinned"))
    sections.append(
        {
            "label": "Unpin from Dock" if pinned else "Pin to Dock",
            "tooltip": (
                "Remove this app from the dock"
                if pinned
                else "Pin this app to the dock"
            ),
            "action": "pin",
            "argument": "",
        }
    )

    if is_group:
        sections.append({"separator": True})
        ids = ",".join(
            str(window.get("client_id", window.get("id")))
            for window in grouped_windows
        )
        count = len(grouped_windows)
        all_minimized = all(
            bool(window.get("minimized")) for window in grouped_windows
        )
        sections.append(
            {
                "label": (
                    "Restore All Windows"
                    if all_minimized
                    else "Minimize All Windows"
                ),
                "tooltip": (
                    f"Restore all {count} grouped windows"
                    if all_minimized
                    else f"Minimize all {count} grouped windows"
                ),
                "action": "restore-all" if all_minimized else "minimize-all",
                "argument": ids,
            }
        )
        sections.append(
            {
                "label": "Close All Windows",
                "tooltip": f"Close all {count} grouped windows",
                "action": "close-all",
                "argument": ids,
                "danger": True,
            }
        )
        return sections

    if not from_preview:
        return sections

    sections.append({"separator": True})
    state_items: list[dict] = []
    for entry in CLIENT_STATE_MENU:
        if entry is None:
            state_items.append({"separator": True})
            continue
        action, label, tooltip, flag = entry
        state_items.append(
            {
                "label": label,
                "tooltip": tooltip,
                "active": bool(data.get(flag)),
                "action": action,
                "argument": "",
            }
        )
    sections.append(
        {
            "label": "Window State",
            "submenu": "window-state",
            "items": state_items,
        }
    )

    tag_items: list[dict] = []
    for tag in data.get("tags") or []:
        if not isinstance(tag, dict):
            continue
        number = tag.get("n")
        if number is None:
            continue
        tag_items.append(
            {
                "label": f"Tag {number}",
                "tooltip": f"Move to tag {number}",
                "active": bool(tag.get("active")),
                "action": "tag",
                "argument": str(number),
            }
        )
    if tag_items:
        sections.append(
            {
                "label": "Move to Tag",
                "submenu": "move-tag",
                "items": tag_items,
            }
        )

    monitor_items: list[dict] = []
    for monitor in data.get("monitors") or []:
        if not isinstance(monitor, dict):
            continue
        name = str(monitor.get("name") or "")
        if not name:
            continue
        monitor_items.append(
            {
                "label": name,
                "tooltip": f"Move to {name}",
                "active": bool(monitor.get("active")),
                "action": "monitor",
                "argument": name,
            }
        )
    if len(monitor_items) > 1:
        sections.append(
            {
                "label": "Move to Monitor",
                "submenu": "move-monitor",
                "items": monitor_items,
            }
        )

    sections.append({"separator": True})
    for action, label, tooltip, danger in CLIENT_ACTION_MENU:
        sections.append(
            {
                "label": label,
                "tooltip": tooltip,
                "action": action,
                "argument": "",
                "danger": danger,
            }
        )
    return sections
