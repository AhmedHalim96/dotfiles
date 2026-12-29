"""XDG desktop-entry indexing, fuzzy ranking and launching for Peel Launcher.

The parser and ranking code is stdlib-only so it can be tested without GTK or
a display. Launching uses Gio's desktop-entry implementation when available so
field codes, Terminal=, DBusActivatable= and desktop actions stay compliant.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class DesktopAction:
    action_id: str
    name: str
    exec: str = ""
    icon: str = ""


@dataclass(frozen=True)
class AppEntry:
    desktop_id: str
    path: str
    name: str
    generic: str = ""
    comment: str = ""
    icon: str = ""
    exec: str = ""
    terminal: bool = False
    keywords: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    actions: tuple[DesktopAction, ...] = ()
    extra_terms: tuple[str, ...] = field(default_factory=tuple)


def _locale_candidates(env: dict[str, str]) -> list[str]:
    value = (
        env.get("LC_ALL")
        or env.get("LC_MESSAGES")
        or env.get("LANG")
        or ""
    ).split(".", 1)[0]
    value = value.split("@", 1)[0]
    if not value or value in ("C", "POSIX"):
        return []
    candidates = [value]
    if "_" in value:
        candidates.append(value.split("_", 1)[0])
    return candidates


def _localized(entry: dict[str, str], key: str, locales: list[str]) -> str:
    for locale in locales:
        value = entry.get(f"{key}[{locale}]")
        if value:
            return value
    return entry.get(key, "")


def _split_list(value: str) -> tuple[str, ...]:
    return tuple(
        piece.strip()
        for piece in str(value or "").split(";")
        if piece.strip()
    )


def _unescape(value: str) -> str:
    """Unescape the escapes defined for desktop-entry string values."""
    result: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            nxt = value[index + 1]
            mapping = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}
            if nxt in mapping:
                result.append(mapping[nxt])
                index += 2
                continue
        result.append(char)
        index += 1
    return "".join(result)


def _parse_desktop_file(path: Path) -> dict[str, dict[str, str]]:
    groups: dict[str, dict[str, str]] = {}
    group: str | None = None
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1].strip()
            if not group.startswith("Desktop Entry") and not group.startswith(
                "Desktop Action "
            ):
                group = None
            if group is not None:
                groups.setdefault(group, {})
            continue
        if group is None or "=" not in line:
            continue
        key, value = line.split("=", 1)
        groups[group][key.strip()] = value.strip()
    return groups


def _try_exec_available(command: str) -> bool:
    token = command.strip().split()[0] if command.strip() else ""
    if not token:
        return True
    if token.startswith("~"):
        token = os.path.expanduser(token)
    if "/" in token:
        return os.access(token, os.X_OK)
    return shutil.which(token) is not None


def _desktop_allowed(raw: dict[str, str], env: dict[str, str]) -> bool:
    if raw.get("Hidden", "").lower() == "true":
        return False
    if raw.get("NoDisplay", "").lower() == "true":
        return False
    if raw.get("Type", "Application") != "Application":
        return False
    if raw.get("TryExec") and not _try_exec_available(raw["TryExec"]):
        return False
    current = {
        item.strip().lower()
        for item in (env.get("XDG_CURRENT_DESKTOP") or "").split(":")
        if item.strip()
    }
    only = {item.lower() for item in _split_list(raw.get("OnlyShowIn", ""))}
    if only and current and not (only & current):
        return False
    not_show = {
        item.lower() for item in _split_list(raw.get("NotShowIn", ""))
    }
    if not_show and current and (not_show & current):
        return False
    return True


def parse_desktop_file(
    path: Path,
    desktop_id: str | None = None,
    env: dict[str, str] | None = None,
) -> AppEntry | None:
    env = os.environ if env is None else env
    groups = _parse_desktop_file(path)
    raw = groups.get("Desktop Entry")
    if not raw or not _desktop_allowed(raw, env):
        return None
    name = _localized(raw, "Name", _locale_candidates(env)).strip()
    if not name:
        return None
    actions: list[DesktopAction] = []
    for action_id in _split_list(raw.get("Actions", "")):
        action_raw = groups.get(f"Desktop Action {action_id}") or {}
        action_name = _localized(
            action_raw, "Name", _locale_candidates(env)
        ).strip()
        if not action_name:
            continue
        actions.append(
            DesktopAction(
                action_id=action_id,
                name=action_name,
                exec=_unescape(action_raw.get("Exec", "")),
                icon=action_raw.get("Icon", ""),
            )
        )
    keywords = tuple(
        term
        for raw_kw in _split_list(raw.get("Keywords", ""))
        for term in raw_kw.split()
        if term
    )
    return AppEntry(
        desktop_id=desktop_id or path.name,
        path=str(path),
        name=_unescape(name),
        generic=_unescape(
            _localized(raw, "GenericName", _locale_candidates(env))
        ),
        comment=_unescape(
            _localized(raw, "Comment", _locale_candidates(env))
        ),
        icon=raw.get("Icon", ""),
        exec=_unescape(raw.get("Exec", "")),
        terminal=raw.get("Terminal", "").lower() == "true",
        keywords=keywords,
        categories=_split_list(raw.get("Categories", "")),
        actions=tuple(actions),
    )


def xdg_app_dirs(env: dict[str, str] | None = None) -> list[Path]:
    env = os.environ if env is None else env
    home = Path(env.get("HOME") or Path.home()).expanduser()
    data_home = Path(
        env.get("XDG_DATA_HOME") or (home / ".local" / "share")
    ).expanduser()
    raw_dirs = env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    data_dirs = [
        Path(piece).expanduser()
        for piece in raw_dirs.split(":")
        if piece
    ] or [Path("/usr/local/share"), Path("/usr/share")]
    roots = [data_home, *data_dirs]
    return [root / "applications" for root in roots]


def load_entries(
    env: dict[str, str] | None = None,
    app_dirs: list[Path] | None = None,
) -> list[AppEntry]:
    env = os.environ if env is None else env
    directories = app_dirs if app_dirs is not None else xdg_app_dirs(env)
    entries: dict[str, AppEntry] = {}
    seen: set[str] = set()
    for directory in directories:
        if not directory.is_dir():
            continue
        try:
            files = sorted(directory.rglob("*.desktop"))
        except OSError:
            continue
        for path in files:
            try:
                relative = path.relative_to(directory)
            except ValueError:
                continue
            desktop_id = relative.as_posix().replace("/", "-")
            # A higher-priority file always masks the same desktop ID, even
            # when it is Hidden=true, NoDisplay=true or otherwise filtered.
            if desktop_id in seen:
                continue
            seen.add(desktop_id)
            entry = parse_desktop_file(path, desktop_id, env)
            if entry is not None:
                entries[desktop_id] = entry
    return list(entries.values())


def _subsequence_score(needle: str, haystack: str) -> float | None:
    if not needle:
        return 0.0
    positions: list[int] = []
    start = 0
    for char in needle:
        found = haystack.find(char, start)
        if found == -1:
            return None
        positions.append(found)
        start = found + 1
    span = positions[-1] - positions[0] + 1
    consecutive = sum(
        1
        for left, right in zip(positions, positions[1:])
        if right == left + 1
    )
    density = len(positions) / max(1, span)
    if len(positions) <= 1:
        return 0.5
    continuity = consecutive / max(1, len(positions) - 1)
    return max(0.0, min(1.0, 0.45 * density + 0.55 * continuity))


def _text_match_score(token: str, text: str) -> float:
    text = (text or "").lower()
    if not text:
        return 0.0
    if text == token:
        return 100.0
    if text.startswith(token):
        return 90.0
    words = re.split(r"[\s\-_./()]+", text)
    if any(word.startswith(token) for word in words if word):
        return 78.0
    if token in text:
        return 72.0
    fuzzy = _subsequence_score(token, text)
    if fuzzy is None:
        return 0.0
    return 28.0 + 24.0 * fuzzy


def _token_score(token: str, entry: AppEntry) -> float:
    fields = (
        (entry.name, 1.0),
        (" ".join(entry.keywords), 0.88),
        (entry.generic, 0.76),
        (entry.comment, 0.52),
        (entry.desktop_id.removesuffix(".desktop"), 0.48),
        (entry.exec, 0.34),
    )
    best = 0.0
    for text, weight in fields:
        best = max(best, _text_match_score(token, text) * weight)
    return best


def match_score(query: str, entry: AppEntry) -> float | None:
    tokens = [token for token in query.lower().split() if token]
    if not tokens:
        return 0.0
    total = 0.0
    for token in tokens:
        score = _token_score(token, entry)
        if score <= 0:
            return None
        total += score
    return total / len(tokens)


def frecency_weight(
    history: dict | None, desktop_id: str, now: float
) -> float:
    record = (history or {}).get(desktop_id)
    if not isinstance(record, dict):
        return 0.0
    try:
        count = max(0, int(record.get("count", 0)))
        last = float(record.get("last", 0.0))
    except (TypeError, ValueError):
        return 0.0
    if count <= 0:
        return 0.0
    age_days = max(0.0, (now - last) / 86400.0)
    decay = 0.5 ** (age_days / 14.0)
    return float(count) * decay


def rank_entries(
    entries: list[AppEntry],
    query: str = "",
    history: dict | None = None,
    now: float = 0.0,
) -> list[AppEntry]:
    scored: list[tuple[float, str, AppEntry]] = []
    for entry in entries:
        score = match_score(query, entry)
        if score is None:
            continue
        frecency = frecency_weight(history, entry.desktop_id, now)
        scored.append((score + min(60.0, frecency * 8.0), entry.name.lower(), entry))
    scored.sort(key=lambda item: (-item[0], item[1], item[2].desktop_id.lower()))
    return [item[2] for item in scored]


def launch_entry(entry: AppEntry, action_id: str | None = None) -> bool:
    """Launch a desktop entry through Gio so desktop-entry semantics apply."""
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
    except Exception:  # pragma: no cover - Gio is present on the desktop
        return False

    info = None
    try:
        from gi.repository import GioUnix

        info = GioUnix.DesktopAppInfo.new_from_filename(entry.path)
    except Exception:
        info = None
    if info is None:
        try:
            info = Gio.DesktopAppInfo.new_from_filename(entry.path)
        except Exception:
            info = None
    if info is None:
        return False
    context = Gio.AppLaunchContext()
    if action_id:
        info.launch_action(action_id, context)
        return True
    return bool(info.launch(None, context))
