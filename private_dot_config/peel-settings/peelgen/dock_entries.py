"""Parse freedesktop application entries for the Peel dock and its editor."""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DesktopAction:
    id: str
    name: str
    exec: str
    icon: str = ""


@dataclass(frozen=True)
class DesktopEntry:
    id: str
    path: Path
    name: str
    icon: str
    exec: str
    terminal: bool
    startup_wm_class: str
    no_display: bool
    actions: tuple[DesktopAction, ...] = ()


def application_dirs() -> list[Path]:
    home = Path.home()
    data_home = Path(
        os.environ.get("XDG_DATA_HOME") or str(home / ".local/share")
    ).expanduser()
    dirs = [data_home]
    raw_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for item in raw_dirs.split(":"):
        if item:
            dirs.append(Path(item).expanduser())
    for extra in (
        Path("/var/lib/flatpak/exports/share"),
        home / ".local/share/flatpak/exports/share",
    ):
        if extra not in dirs:
            dirs.append(extra)
    return [directory / "applications" for directory in dirs]


def _desktop_id(root: Path, path: Path) -> str:
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = Path(path.name)
    return "-".join(relative.with_suffix("").parts) + ".desktop"


def _parse_entry(desktop_id: str, path: Path) -> DesktopEntry | None:
    sections: dict[str, dict[str, str]] = {}
    section = ""
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1]
                    sections.setdefault(section, {})
                    continue
                if "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                if "[" in key:
                    # Prefer the untranslated key; localized names are optional.
                    continue
                if not section:
                    continue
                sections.setdefault(section, {}).setdefault(key, value.strip())
    except OSError:
        return None
    data = sections.get("Desktop Entry", {})
    if data.get("Type", "Application") != "Application":
        return None
    if data.get("Hidden", "").lower() == "true":
        return None
    actions: list[DesktopAction] = []
    for raw_action in data.get("Actions", "").split(";"):
        action_id = raw_action.strip()
        if not action_id:
            continue
        action_data = sections.get(f"Desktop Action {action_id}") or {}
        action_exec = action_data.get("Exec", "").strip()
        if not action_exec:
            continue
        actions.append(
            DesktopAction(
                id=action_id,
                name=action_data.get("Name") or action_id,
                exec=action_exec,
                icon=action_data.get("Icon", "").strip(),
            )
        )
    return DesktopEntry(
        id=desktop_id,
        path=path,
        name=data.get("Name") or desktop_id,
        icon=data.get("Icon", "").strip(),
        exec=data.get("Exec", "").strip(),
        terminal=data.get("Terminal", "").lower() == "true",
        startup_wm_class=data.get("StartupWMClass", "").strip(),
        no_display=data.get("NoDisplay", "").lower() == "true",
        actions=tuple(actions),
    )


def desktop_entries() -> dict[str, DesktopEntry]:
    """Return all installed desktop entries keyed by desktop ID.

    Earlier XDG data directories win, matching freedesktop lookup precedence.
    Hidden entries in a higher-priority directory mask lower-priority copies.
    """
    found: dict[str, DesktopEntry | None] = {}
    for root in application_dirs():
        if not root.is_dir():
            continue
        try:
            paths = sorted(root.rglob("*.desktop"))
        except OSError:
            continue
        for path in paths:
            if not path.is_file():
                continue
            desktop_id = _desktop_id(root, path)
            if desktop_id in found:
                continue
            # Mark the ID seen even when the higher-priority file is Hidden.
            found[desktop_id] = _parse_entry(desktop_id, path)
    return {key: value for key, value in found.items() if value is not None}


def find_desktop_entry(
    desktop_id: str, entries: dict[str, DesktopEntry] | None = None
) -> DesktopEntry | None:
    entries = entries if entries is not None else desktop_entries()
    return entries.get(desktop_id)


def installed_desktop_entries(
    entries: dict[str, DesktopEntry] | None = None,
) -> list[DesktopEntry]:
    entries = entries if entries is not None else desktop_entries()
    return sorted(
        (entry for entry in entries.values() if not entry.no_display),
        key=lambda entry: (entry.name.casefold(), entry.id.casefold()),
    )


_FIELD_CODE_RE = re.compile(r"%[fFuUdDnNickvm]")


def desktop_exec_argv(exec_line: str) -> list[str]:
    """Turn a desktop Exec line into an argv list without field codes."""
    if not isinstance(exec_line, str):
        return []
    cleaned = exec_line.replace("%%", "\0")
    cleaned = _FIELD_CODE_RE.sub("", cleaned)
    cleaned = cleaned.replace("\0", "%")
    try:
        tokens = shlex.split(cleaned)
    except ValueError:
        tokens = cleaned.split()
    return [token for token in tokens if token != ""]


def executable_basename(command: str) -> str:
    """Best-effort basename of the executable in a desktop Exec or shell line."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in ("env",):
            index += 1
            continue
        if token.startswith("-") and index > 0:
            index += 1
            continue
        if "=" in token and not token.startswith("/") and index == 0:
            index += 1
            continue
        name = os.path.basename(token)
        if name:
            return name
        index += 1
    return ""


def entry_match_keys(entry: DesktopEntry) -> set[str]:
    keys = {
        entry.id.casefold(),
        entry.id.removesuffix(".desktop").casefold(),
    }
    if entry.startup_wm_class:
        keys.add(entry.startup_wm_class.casefold())
    executable = executable_basename(entry.exec)
    if executable:
        keys.add(executable.casefold())
    return {key for key in keys if key}
