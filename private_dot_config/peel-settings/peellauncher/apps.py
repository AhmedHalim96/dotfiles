"""XDG desktop-entry indexing, fuzzy ranking and launching for Peel Launcher.

The parser and ranking code is stdlib-only so it can be tested without GTK or
a display. Launching uses Gio's desktop-entry implementation when available so
field codes, Terminal=, DBusActivatable= and desktop actions stay compliant.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class DesktopAction:
    action_id: str
    name: str
    exec: str = ""
    icon: str = ""


MATCH_FIELD_NAMES = (
    "filename",
    "name",
    "generic",
    "exec",
    "categories",
    "keywords",
    "comment",
)
DEFAULT_MATCH_FIELDS = (
    "filename",
    "name",
    "generic",
    "exec",
    "categories",
    "keywords",
    "comment",
)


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
    action_id: str | None = None
    extra_terms: tuple[str, ...] = field(default_factory=tuple)
    # Search-only entries (e.g. generated Settings pages) stay out of the
    # empty-query application list but are matched as soon as the user types.
    search_only: bool = False
    # Direct commands are used for PATH executables and typed shell commands.
    command: tuple[str, ...] = ()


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
        if (
            action_raw.get("Hidden", "").lower() == "true"
            or action_raw.get("NoDisplay", "").lower() == "true"
        ):
            continue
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
        search_only=raw.get("X-Peel-Search-Only", "").lower() == "true",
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


def expand_desktop_actions(entries: list[AppEntry]) -> list[AppEntry]:
    """Append desktop-action entries the way fuzzel's ``--show-actions`` does."""
    expanded: list[AppEntry] = []
    for entry in entries:
        expanded.append(entry)
        for action in entry.actions:
            expanded.append(
                AppEntry(
                    desktop_id=entry.desktop_id,
                    path=entry.path,
                    name=f"{entry.name} — {action.name}",
                    generic=entry.generic,
                    comment=entry.comment,
                    icon=action.icon or entry.icon,
                    exec=action.exec or entry.exec,
                    terminal=entry.terminal,
                    keywords=entry.keywords,
                    categories=entry.categories,
                    actions=entry.actions,
                    action_id=action.action_id,
                    search_only=entry.search_only,
                )
            )
    return expanded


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


def _query_tokens(query: str) -> list[str]:
    return [token for token in query.lower().split() if token]


def _token_score(
    token: str,
    entry: AppEntry,
    fields: frozenset[str] = frozenset(DEFAULT_MATCH_FIELDS),
) -> float:
    # PATH executables are listed by filename only; avoid scanning the
    # synthetic placeholder comment/id/exec fields for every one of the
    # thousands of entries on each keystroke.
    if entry.desktop_id.startswith("exec:"):
        if "name" in fields or "filename" in fields:
            return _text_match_score(token, entry.name)
        return 0.0
    candidates: list[tuple[str, float]] = []
    if "name" in fields:
        candidates.append((entry.name, 1.0))
    if "keywords" in fields and entry.keywords:
        candidates.append((" ".join(entry.keywords), 0.88))
    if "generic" in fields:
        candidates.append((entry.generic, 0.76))
    if "comment" in fields:
        candidates.append((entry.comment, 0.52))
    if "filename" in fields:
        candidates.append((entry.desktop_id.removesuffix(".desktop"), 0.48))
    if "categories" in fields and entry.categories:
        candidates.append((" ".join(entry.categories), 0.46))
    if "exec" in fields:
        candidates.append((entry.exec, 0.34))
    best = 0.0
    for text, weight in candidates:
        if text:
            best = max(best, _text_match_score(token, text) * weight)
    return best


def score_text_tokens(tokens: list[str], text: str) -> float | None:
    if not tokens:
        return 0.0
    total = 0.0
    for token in tokens:
        score = _text_match_score(token, text)
        if score <= 0:
            return None
        total += score
    return total / len(tokens)


def score_text(query: str, text: str) -> float | None:
    """Score all whitespace-separated query tokens against one text value."""
    return score_text_tokens(_query_tokens(query), text)


def match_score_tokens(
    tokens: list[str],
    entry: AppEntry,
    fields: tuple[str, ...] | list[str] | frozenset[str] | None = None,
) -> float | None:
    if not tokens:
        return 0.0
    field_set = (
        frozenset(DEFAULT_MATCH_FIELDS)
        if fields is None
        else frozenset(fields)
    )
    total = 0.0
    for token in tokens:
        score = _token_score(token, entry, field_set)
        if score <= 0:
            return None
        total += score
    return total / len(tokens)


def match_score(
    query: str,
    entry: AppEntry,
    fields: tuple[str, ...] | list[str] | frozenset[str] | None = None,
) -> float | None:
    return match_score_tokens(_query_tokens(query), entry, fields)


def path_directories(env: dict[str, str] | None = None) -> list[Path]:
    env = os.environ if env is None else env
    raw = env.get("PATH") or os.defpath
    directories: list[Path] = []
    seen: set[str] = set()
    for piece in raw.split(":"):
        if not piece or piece in seen:
            continue
        seen.add(piece)
        directories.append(Path(piece).expanduser())
    return directories


def load_path_executables(
    env: dict[str, str] | None = None,
    path_dirs: list[Path] | None = None,
) -> list[AppEntry]:
    """Index executable files from PATH, first match winning like execvp."""
    env = os.environ if env is None else env
    directories = path_dirs if path_dirs is not None else path_directories(env)
    entries: list[AppEntry] = []
    seen: set[str] = set()
    for directory in directories:
        try:
            with os.scandir(directory) as iterator:
                items = sorted(iterator, key=lambda item: item.name)
        except OSError:
            continue
        for item in items:
            name = item.name
            if name in (".", "..") or name in seen:
                continue
            try:
                # DirEntry.is_file() uses d_type where available, avoiding an
                # extra stat on every file in large PATH directories.
                if not item.is_file() or not os.access(item.path, os.X_OK):
                    continue
            except OSError:
                continue
            seen.add(name)
            entries.append(
                AppEntry(
                    desktop_id=f"exec:{name}",
                    path=item.path,
                    name=name,
                    comment="Executable in PATH",
                    icon="utilities-terminal",
                    exec=name,
                    command=(item.path,),
                )
            )
    return entries


def resolve_executable(
    name: str, env: dict[str, str] | None = None
) -> str | None:
    env = os.environ if env is None else env
    if not name:
        return None
    if "/" in name or name.startswith("~"):
        candidate = Path(name).expanduser()
        try:
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate.absolute())
        except OSError:
            return None
        return None
    return shutil.which(name, path=env.get("PATH"))


def run_command_entry(
    query: str, env: dict[str, str] | None = None
) -> AppEntry | None:
    """Create a synthetic runnable entry for ``command arg...`` input."""
    text = str(query or "").strip()
    if not text:
        return None
    try:
        argv = shlex.split(text)
    except ValueError:
        return None
    if not argv:
        return None
    executable = resolve_executable(argv[0], env)
    if not executable:
        return None
    return AppEntry(
        desktop_id=f"run:{text}",
        path=executable,
        name=f"Run: {text}",
        comment=executable,
        icon="system-run",
        exec=text,
        command=(executable, *argv[1:]),
    )


def expand_desktop_exec(
    exec_line: str, entry: AppEntry | None = None
) -> tuple[str, ...]:
    """Expand an Exec line for prefix/terminal launches.

    Field codes that refer to selected files/URLs are removed (the launcher
    does not open entries with arguments), while %c, %k, %i and %% expand
    according to the Desktop Entry specification.
    """
    try:
        tokens = shlex.split(exec_line)
    except ValueError:
        return ()
    result: list[str] = []
    for token in tokens:
        if token in ("%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%v", "%m"):
            continue
        if token == "%i":
            if entry is not None and entry.icon:
                result.extend(["--icon", entry.icon])
            continue
        if "%" not in token:
            result.append(token)
            continue
        pieces: list[str] = []
        index = 0
        while index < len(token):
            if token[index] == "%" and index + 1 < len(token):
                code = token[index + 1]
                if code == "%":
                    pieces.append("%")
                elif code == "c":
                    pieces.append(entry.name if entry is not None else "")
                elif code == "k":
                    pieces.append(entry.path if entry is not None else "")
                # Other field codes expand to nothing in launcher context.
                index += 2
                continue
            pieces.append(token[index])
            index += 1
        expanded = "".join(pieces)
        if expanded:
            result.append(expanded)
    return tuple(result)


def _terminal_command(
    command: tuple[str, ...], terminal: tuple[str, ...]
) -> tuple[str, ...]:
    """Wrap ``command`` in a fuzzel-style terminal template."""
    if not command or not terminal:
        return command
    executable = command[0]
    expanded: list[str] = []
    standalone: list[int] = []
    replaced = False
    for token in terminal:
        if "{cmd}" in token:
            replaced = True
            if token == "{cmd}":
                standalone.append(len(expanded))
                expanded.append(executable)
            else:
                expanded.append(token.replace("{cmd}", executable))
        else:
            expanded.append(token)
    if not replaced:
        return (*terminal, *command)
    if standalone:
        index = standalone[-1]
        expanded[index : index + 1] = list(command)
    return tuple(expanded)


def _clean_ld_preload(value: str) -> str:
    """Drop gtk4-layer-shell entries while preserving other preloads.

    The standalone launcher re-execs with libgtk4-layer-shell preloaded so
    GTK4 can create layer-shell windows. That preload must never leak into
    applications launched from it: GTK3/Chromium/Electron apps can crash
    while initializing if GTK4 and its layer-shell library are injected.
    """
    kept = [
        entry
        for entry in re.split(r"[\s:]+", value or "")
        if entry and "libgtk4-layer-shell" not in os.path.basename(entry)
    ]
    return ":".join(kept)


def launch_environment(
    env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Return a child-process environment without the launcher preload."""
    child_env = dict(os.environ if env is None else env)
    preload = child_env.get("LD_PRELOAD")
    if preload:
        cleaned = _clean_ld_preload(preload)
        if cleaned:
            child_env["LD_PRELOAD"] = cleaned
        else:
            child_env.pop("LD_PRELOAD", None)
    return child_env


@contextmanager
def temporary_launch_environment():
    """Temporarily sanitize LD_PRELOAD for Gio's in-process spawning."""
    original = os.environ.get("LD_PRELOAD")
    sanitized = launch_environment()
    if "LD_PRELOAD" in sanitized:
        os.environ["LD_PRELOAD"] = sanitized["LD_PRELOAD"]
    else:
        os.environ.pop("LD_PRELOAD", None)
    try:
        yield
    finally:
        if original is None:
            os.environ.pop("LD_PRELOAD", None)
        else:
            os.environ["LD_PRELOAD"] = original


def launch_command(
    command: tuple[str, ...] | list[str],
    prefix: tuple[str, ...] | list[str] = (),
    env: dict[str, str] | None = None,
    extra_env: dict[str, str] | None = None,
) -> bool:
    """Spawn a direct command detached from the launcher process."""
    argv = [*prefix, *command]
    if not argv:
        return False
    child_env = launch_environment(env)
    if extra_env:
        child_env.update(extra_env)
    try:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
            env=child_env,
        )
    except OSError:
        return False
    return True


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
    fields: tuple[str, ...] | list[str] | frozenset[str] | None = None,
) -> list[AppEntry]:
    tokens = _query_tokens(query)
    field_set = (
        frozenset(DEFAULT_MATCH_FIELDS)
        if fields is None
        else frozenset(fields)
    )
    scored: list[tuple[float, str, AppEntry]] = []
    if not tokens:
        for entry in entries:
            frecency = frecency_weight(history, entry.desktop_id, now)
            scored.append((frecency, entry.name.lower(), entry))
    else:
        for entry in entries:
            score = match_score_tokens(tokens, entry, field_set)
            if score is None:
                continue
            frecency = frecency_weight(history, entry.desktop_id, now)
            scored.append(
                (score + min(60.0, frecency * 8.0), entry.name.lower(), entry)
            )
    scored.sort(
        key=lambda item: (-item[0], item[1], item[2].desktop_id.lower())
    )
    return [item[2] for item in scored]


def launch_entry(
    entry: AppEntry,
    action_id: str | None = None,
    prefix: tuple[str, ...] = (),
    terminal: tuple[str, ...] = (),
) -> bool:
    """Launch a desktop entry through Gio so desktop-entry semantics apply."""
    if action_id is None:
        action_id = entry.action_id
    if entry.command:
        return launch_command(entry.command, prefix=prefix)
    if prefix or (terminal and entry.terminal):
        exec_line = entry.exec
        if action_id:
            action = next(
                (item for item in entry.actions if item.action_id == action_id),
                None,
            )
            if action is None:
                return False
            exec_line = action.exec or entry.exec
        argv = expand_desktop_exec(exec_line, entry)
        if not argv:
            return False
        if entry.terminal and terminal:
            argv = _terminal_command(argv, terminal)
        extra_env = (
            {
                "DESKTOP_ENTRY_ID": entry.desktop_id,
                "FUZZEL_DESKTOP_FILE_ID": entry.desktop_id,
            }
            if prefix
            else None
        )
        return launch_command(argv, prefix=prefix, extra_env=extra_env)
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
    with temporary_launch_environment():
        if action_id:
            info.launch_action(action_id, context)
            return True
        return bool(info.launch(None, context))
