"""Mango keybinding catalog and read-only parser for the current config."""

from __future__ import annotations

from pathlib import Path

# Common actions with a human title and a placeholder for the argument value.
MANGO_ACTION_CATALOG: tuple[dict[str, str], ...] = (
    {
        "action": "spawn",
        "title": "Spawn command",
        "hint": "kitty",
        "group": "Applications",
    },
    {
        "action": "spawn_shell",
        "title": "Spawn shell command",
        "hint": "peel screenshot fullscreen --no-edit",
        "group": "Applications",
    },
    {
        "action": "focusstack",
        "title": "Focus next/previous window",
        "hint": "next",
        "group": "Windows",
    },
    {
        "action": "focusdir",
        "title": "Focus window in direction",
        "hint": "left",
        "group": "Windows",
    },
    {
        "action": "exchange_client",
        "title": "Swap window in direction",
        "hint": "left",
        "group": "Windows",
    },
    {
        "action": "killclient",
        "title": "Close window",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "togglefloating",
        "title": "Toggle floating",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "togglefullscreen",
        "title": "Toggle fullscreen",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "togglemaximizescreen",
        "title": "Toggle maximize",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "togglefakefullscreen",
        "title": "Toggle fake fullscreen",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "minimized",
        "title": "Minimize window",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "restore_minimized",
        "title": "Restore minimized window",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "toggle_scratchpad",
        "title": "Toggle scratchpad",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "toggleglobal",
        "title": "Toggle global window",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "togglejump",
        "title": "Toggle jump focus",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "toggleoverlay",
        "title": "Toggle overlay",
        "hint": "",
        "group": "Windows",
    },
    {
        "action": "movewin",
        "title": "Move window",
        "hint": "+0,-50",
        "group": "Windows",
    },
    {
        "action": "resizewin",
        "title": "Resize window",
        "hint": "+0,+50",
        "group": "Windows",
    },
    {
        "action": "view",
        "title": "View tag",
        "hint": "1",
        "group": "Tags and monitors",
    },
    {
        "action": "tag",
        "title": "Move window to tag",
        "hint": "1,0",
        "group": "Tags and monitors",
    },
    {
        "action": "tagsilent",
        "title": "Move window to tag silently",
        "hint": "1,0",
        "group": "Tags and monitors",
    },
    {
        "action": "toggleview",
        "title": "Toggle tag in view",
        "hint": "1",
        "group": "Tags and monitors",
    },
    {
        "action": "viewtoleft",
        "title": "View tag to the left",
        "hint": "0",
        "group": "Tags and monitors",
    },
    {
        "action": "viewtoright",
        "title": "View tag to the right",
        "hint": "0",
        "group": "Tags and monitors",
    },
    {
        "action": "viewtoleft_have_client",
        "title": "View left tag with window",
        "hint": "0",
        "group": "Tags and monitors",
    },
    {
        "action": "viewtoright_have_client",
        "title": "View right tag with window",
        "hint": "0",
        "group": "Tags and monitors",
    },
    {
        "action": "tagtoleft",
        "title": "Move window to left tag",
        "hint": "0",
        "group": "Tags and monitors",
    },
    {
        "action": "tagtoright",
        "title": "Move window to right tag",
        "hint": "0",
        "group": "Tags and monitors",
    },
    {
        "action": "tagmon",
        "title": "Send window to monitor",
        "hint": "left",
        "group": "Tags and monitors",
    },
    {
        "action": "focusmon",
        "title": "Focus monitor",
        "hint": "left",
        "group": "Tags and monitors",
    },
    {
        "action": "incgaps",
        "title": "Increase gaps",
        "hint": "1",
        "group": "Layout",
    },
    {
        "action": "togglegaps",
        "title": "Toggle gaps",
        "hint": "",
        "group": "Layout",
    },
    {
        "action": "set_proportion",
        "title": "Set proportion",
        "hint": "1.0",
        "group": "Layout",
    },
    {
        "action": "switch_proportion_preset",
        "title": "Switch proportion preset",
        "hint": "",
        "group": "Layout",
    },
    {
        "action": "scroller_stack",
        "title": "Scroller stack",
        "hint": "left",
        "group": "Layout",
    },
    {
        "action": "dwindle_toggle_split_direction",
        "title": "Dwindle split direction",
        "hint": "",
        "group": "Layout",
    },
    {
        "action": "switch_layout",
        "title": "Switch layout",
        "hint": "scroller",
        "group": "Layout",
    },
    {
        "action": "setlayout",
        "title": "Set layout",
        "hint": "scroller",
        "group": "Layout",
    },
    {
        "action": "setkeymode",
        "title": "Switch key mode",
        "hint": "default",
        "group": "Modes and system",
    },
    {
        "action": "reload_config",
        "title": "Reload Mango config",
        "hint": "",
        "group": "Modes and system",
    },
    {
        "action": "quit",
        "title": "Quit Mango",
        "hint": "",
        "group": "Modes and system",
    },
)

_ACTION_BY_KEY = {item["action"]: item for item in MANGO_ACTION_CATALOG}
MODIFIERS = ("SUPER", "CTRL", "ALT", "SHIFT")
DEFAULT_MODES = ("default", "common", "media", "apps", "resize", "comboview")


def action_choices(current: list[dict] | None = None) -> list[dict[str, str]]:
    """Return the action catalog plus any unknown actions found in config."""
    choices = [dict(item) for item in MANGO_ACTION_CATALOG]
    known = {item["action"] for item in choices}
    for entry in current or ():
        action = str(entry.get("action") or "").strip()
        if action and action not in known:
            known.add(action)
            choices.append(
                {
                    "action": action,
                    "title": "Custom Mango action",
                    "hint": "",
                    "group": "Custom",
                }
            )
    return choices


def action_hint(action: str) -> str:
    return _ACTION_BY_KEY.get(action, {}).get("hint", "")


def mode_choices(
    current: list[dict] | None = None, bindings: list[dict] | None = None
) -> list[str]:
    modes = list(DEFAULT_MODES)
    for item in [*(current or ()), *(bindings or ())]:
        mode = str(item.get("mode") or "default").strip() or "default"
        if mode not in modes:
            modes.append(mode)
    return modes


def format_keybinding(mods: str, key: str) -> str:
    mods = str(mods or "NONE").strip().upper()
    key = str(key or "").strip()
    if not mods or mods == "NONE":
        return key
    return f"{mods.replace('+', ' + ')} + {key}"


def _resolve_source(value: str, origin: Path) -> Path | None:
    raw = value.strip().strip('"').strip("'")
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = origin.parent / path
    return path


def _walk_config(
    path: Path,
    seen: set[Path],
    state: dict[str, str],
    entries: list[dict],
) -> None:
    try:
        resolved = path.resolve()
    except OSError:
        return
    if resolved in seen or not path.is_file():
        return
    seen.add(resolved)
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip()
        if name == "source":
            source = _resolve_source(value, path)
            if source is not None:
                _walk_config(source, seen, state, entries)
            continue
        if name == "key_mode":
            state["mode"] = value or "default"
            continue
        if name != "bind":
            continue
        parts = [part.strip() for part in value.split(",")]
        if len(parts) < 3:
            continue
        mods = parts[0].upper() or "NONE"
        key = parts[1]
        action = parts[2]
        if not key or not action:
            continue
        entries.append(
            {
                "mode": state.get("mode") or "default",
                "mods": mods,
                "key": key,
                "action": action,
                "args": ",".join(parts[3:]).strip(),
                "source": path.name,
            }
        )


def binding_shortcut(binding: dict) -> tuple[str, str, str]:
    """Return a comparison key for a binding's mode, modifiers and key."""
    mode = str(binding.get("mode") or "default").strip() or "default"
    parts: list[str] = []
    for part in str(binding.get("mods") or "NONE").upper().split("+"):
        part = part.strip()
        if part and part != "NONE" and part not in parts:
            parts.append(part)
    mods = "+".join(sorted(parts)) if parts else "NONE"
    return mode, mods, str(binding.get("key") or "").strip()


def _clean_binding(binding: dict) -> dict:
    return {
        "mode": str(binding.get("mode") or "default"),
        "mods": str(binding.get("mods") or "NONE"),
        "key": str(binding.get("key") or ""),
        "action": str(binding.get("action") or ""),
        "args": str(binding.get("args") or ""),
        "label": str(binding.get("label") or ""),
    }


def merge_keybindings(
    current: list[dict] | None, managed: list[dict] | None
) -> list[dict]:
    """Merge active Mango bindings with Peel-managed overrides.

    Managed entries replace a current entry with the same mode, modifiers and
    key in place; remaining managed entries are appended. Each returned row
    keeps whether it is managed and, for overridden hand-written entries, the
    original binding so the UI can revert it.
    """
    overrides: dict[tuple[str, str, str], dict] = {}
    for binding in managed or []:
        if not isinstance(binding, dict) or not str(binding.get("key") or "").strip():
            continue
        overrides[binding_shortcut(binding)] = _clean_binding(binding)

    rows: list[dict] = []
    matched: set[tuple[str, str, str]] = set()
    for entry in current or []:
        if not isinstance(entry, dict):
            continue
        source = str(entry.get("source") or "")
        clean = _clean_binding(entry)
        shortcut = binding_shortcut(clean)
        if shortcut in overrides:
            if shortcut in matched:
                continue
            matched.add(shortcut)
            original = clean if source != "peel.conf" else None
            rows.append(
                {
                    "binding": dict(overrides[shortcut]),
                    "managed": True,
                    "original_current": original,
                    "source": source,
                }
            )
            continue
        rows.append(
            {
                "binding": clean,
                "managed": False,
                "original_current": clean,
                "source": source,
            }
        )

    for shortcut, binding in overrides.items():
        if shortcut not in matched:
            rows.append(
                {
                    "binding": dict(binding),
                    "managed": True,
                    "original_current": None,
                    "source": "peel.conf",
                }
            )
    return rows


def current_mango_keybindings(mango_dir: Path) -> list[dict]:
    """Parse active ``bind=`` lines from Mango's sourced config files."""
    config = Path(mango_dir) / "config.conf"
    if not config.is_file():
        fallback = Path(mango_dir) / "conf.d/keybinds.conf"
        config = fallback if fallback.is_file() else config
    entries: list[dict] = []
    _walk_config(config, set(), {"mode": "default"}, entries)
    return entries


__all__ = [
    "DEFAULT_MODES",
    "MANGO_ACTION_CATALOG",
    "MODIFIERS",
    "action_choices",
    "action_hint",
    "binding_shortcut",
    "current_mango_keybindings",
    "format_keybinding",
    "merge_keybindings",
    "mode_choices",
]
