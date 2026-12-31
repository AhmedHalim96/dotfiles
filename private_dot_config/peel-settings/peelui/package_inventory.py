"""Read-only package/cache inventory, search and cache cleanup helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .package_core import (
    _ANSI_RE,
    _INSTALLED_MARKER_RE,
    _SEARCH_HEADER_RE,
    _UPDATE_LINE_RE,
    AUR_HELPERS,
    DEFAULT_PACMAN_CACHE_DIR,
    PACMAN_CONF,
    AurCache,
    CacheInfo,
    PackageInfo,
    UpdateInfo,
    _normalize_package_names,
)

def find_aur_helper_path() -> str | None:
    """Return the first installed AUR helper path."""
    for helper in AUR_HELPERS:
        path = shutil.which(helper)
        if path:
            return path
    return None


def parse_pacman_cache_dirs(text: str) -> list[Path]:
    """Return CacheDir entries from pacman.conf, falling back to the default."""
    dirs: list[Path] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip().lower() != "cachedir":
            continue
        value = value.strip().strip('"').strip("'")
        if not value:
            continue
        path = Path(os.path.expanduser(value))
        if path not in dirs:
            dirs.append(path)
    return dirs or [DEFAULT_PACMAN_CACHE_DIR]


def read_pacman_cache_dirs(conf_path: Path | str = PACMAN_CONF) -> list[Path]:
    try:
        text = Path(conf_path).read_text(encoding="utf-8")
    except OSError:
        return [DEFAULT_PACMAN_CACHE_DIR]
    return parse_pacman_cache_dirs(text)


def parse_ignorepkg(text: str) -> list[str]:
    """Return active IgnorePkg entries from the [options] section."""
    entries: list[str] = []
    in_options = False
    for raw in text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_options = stripped.lower() == "[options]"
            continue
        if not in_options:
            continue
        line = raw.split("#", 1)[0]
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip().lower() != "ignorepkg":
            continue
        for item in value.split(","):
            item = item.strip().strip("'\"")
            if item and item not in entries:
                entries.append(item)
    return entries


def set_ignorepkg(text: str, package: str, pinned: bool) -> str:
    """Return pacman.conf text with ``package`` added to/removed from IgnorePkg."""
    return set_ignorepkg_many(text, [package], pinned)


def set_ignorepkg_many(
    text: str, packages: list[str] | tuple[str, ...], pinned: bool
) -> str:
    """Return pacman.conf text with packages added to/removed from IgnorePkg."""
    names = _normalize_package_names(packages)
    lines = text.splitlines(keepends=True)
    in_options = False
    ignore_indices: list[int] = []
    entries: list[str] = []
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_options = stripped.lower() == "[options]"
            continue
        if not in_options:
            continue
        content = line.split("#", 1)[0]
        if "=" not in content:
            continue
        key, value = content.split("=", 1)
        if key.strip().lower() != "ignorepkg":
            continue
        ignore_indices.append(index)
        for item in value.split(","):
            item = item.strip().strip("'\"")
            if item and item not in entries:
                entries.append(item)
    if pinned:
        for name in names:
            if name not in entries:
                entries.append(name)
    else:
        removals = set(names)
        entries = [item for item in entries if item not in removals]

    if ignore_indices:
        first = ignore_indices[0]
        original = lines[first]
        newline = "\r\n" if original.endswith("\r\n") else "\n"
        indent = original[: len(original) - len(original.lstrip())]
        if entries:
            lines[first] = f"{indent}IgnorePkg = {', '.join(entries)}{newline}"
        else:
            lines[first] = f"{indent}IgnorePkg ={newline}"
        for index in reversed(ignore_indices[1:]):
            del lines[index]
    else:
        newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
        insert_at = None
        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.lower() == "[options]":
                insert_at = index + 1
                if not line.endswith(("\n", "\r")):
                    lines[index] = line + newline
                break
        entry = f"IgnorePkg = {', '.join(names)}{newline}"
        if insert_at is None:
            lines.insert(0, f"[options]{newline}")
            insert_at = 1
        if insert_at > 0 and not lines[insert_at - 1].endswith(("\n", "\r")):
            lines[insert_at - 1] += newline
        lines.insert(insert_at, entry)
    return "".join(lines)


def read_pinned_packages(conf_path: Path | str = PACMAN_CONF) -> list[str]:
    try:
        text = Path(conf_path).read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(str(exc)) from exc
    return parse_ignorepkg(text)


def directory_size(path: Path | str) -> tuple[int, int]:
    """Return ``(bytes, file_count)`` without following symlinks."""
    total = 0
    files = 0
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        child_bytes, child_files = directory_size(entry.path)
                        total += child_bytes
                        files += child_files
                    else:
                        total += entry.stat(follow_symlinks=False).st_size
                        files += 1
                except OSError:
                    continue
    except OSError:
        pass
    return total, files


def aur_cache_paths(home: Path | str | None = None) -> list[tuple[str, Path]]:
    """Return existing AUR helper cache directories in ``~/.cache``."""
    base = Path.home() if home is None else Path(home)
    cache_root = base / ".cache"
    found: list[tuple[str, Path]] = []
    for helper in AUR_HELPERS:
        path = cache_root / helper
        if path.is_dir() and not path.is_symlink():
            found.append((helper, path))
    return found


def format_bytes(size: int) -> str:
    value = float(max(0, int(size)))
    units = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    if index == 0:
        return f"{int(value)} B"
    if value >= 10:
        return f"{value:.1f} {units[index]}"
    return f"{value:.2f} {units[index]}"


def list_orphans(pacman_path: str) -> list[str]:
    result = subprocess.run(
        [pacman_path, "-Qtdq"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode not in (0, 1):
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            detail or f"pacman -Qtdq exited with status {result.returncode}"
        )
    if result.returncode == 1 and not result.stdout.strip():
        return []
    return sorted(
        {line.strip() for line in result.stdout.splitlines() if line.strip()}
    )


def parse_update_lines(text: str) -> tuple[UpdateInfo, ...]:
    updates: list[UpdateInfo] = []
    for raw in text.splitlines():
        line = _ANSI_RE.sub("", raw).strip()
        if not line:
            continue
        match = _UPDATE_LINE_RE.match(line)
        if match:
            updates.append(UpdateInfo(match.group(1), match.group(2), match.group(3)))
    return tuple(updates)


def list_updates(pacman_path: str) -> tuple[UpdateInfo, ...]:
    result = subprocess.run(
        [pacman_path, "-Qu"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode not in (0, 1):
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            detail or f"pacman -Qu exited with status {result.returncode}"
        )
    if result.returncode == 1 and not result.stdout.strip():
        return ()
    return parse_update_lines(result.stdout)


def list_aur_updates(helper_path: str) -> tuple[UpdateInfo, ...]:
    helper = Path(helper_path)
    result = subprocess.run(
        [str(helper), "-Qua"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode not in (0, 1):
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            detail
            or f"{helper.name} -Qua exited with status {result.returncode}"
        )
    if result.returncode == 1 and not result.stdout.strip():
        return ()
    updates = parse_update_lines(result.stdout)
    return tuple(
        sorted(updates, key=lambda item: (item.name.casefold(), item.name))
    )


def search_aur_packages(
    query: str,
    *,
    helper_path: str | None = None,
    limit: int = 50,
) -> list[PackageInfo]:
    """Search AUR packages with yay or paru and return only AUR results."""
    text = str(query or "").strip()
    if not text or len(text) > 200 or "\n" in text or "\r" in text:
        return []
    if text.startswith("-"):
        raise ValueError("search query cannot start with '-'")
    if helper_path:
        helper = helper_path
    else:
        from . import packages as _facade

        helper = _facade.find_aur_helper_path()
    if not helper:
        raise RuntimeError("yay or paru was not found on PATH")
    command = [helper, "-Ss", "--aur", text]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode == 2:
        detail = (result.stderr or result.stdout or "").casefold()
        if "unknown option" in detail or "unrecognized option" in detail or "invalid option" in detail:
            result = subprocess.run(
                [helper, "-Ss", text],
                capture_output=True,
                text=True,
                timeout=60,
            )
            command = [helper, "-Ss", text]
    if result.returncode not in (0, 1):
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            detail
            or f"{Path(helper).name} -Ss --aur exited with status {result.returncode}"
        )
    if result.returncode == 1 and not result.stdout.strip():
        return []
    merged: dict[str, PackageInfo] = {}
    order: list[str] = []
    for item in parse_package_search_output(result.stdout):
        if item.repo != "aur" or item.name in merged:
            continue
        merged[item.name] = item
        order.append(item.name)
    return [merged[name] for name in order][: max(0, int(limit))]


def parse_package_search_output(text: str) -> list[PackageInfo]:
    packages: list[PackageInfo] = []
    current: dict | None = None
    for raw in (text or "").splitlines():
        line = _ANSI_RE.sub("", raw).rstrip()
        if not line:
            continue
        if line[0].isspace():
            if current is not None and not current["description"]:
                current["description"] = line.strip()
            continue
        match = _SEARCH_HEADER_RE.match(line)
        if match:
            repo = match.group("repo")
            name = match.group("name")
            version = match.group("version")
            installed = ""
            marker = _INSTALLED_MARKER_RE.search(match.group("rest"))
            if marker:
                installed = (
                    marker.group("bracket")
                    or marker.group("paren")
                    or version
                ).strip()
            elif repo == "local":
                installed = version
            current = {
                "repo": repo,
                "name": name,
                "version": version,
                "installed": installed,
                "description": "",
            }
            packages.append(current)
        else:
            current = None
    return [
        PackageInfo(
            item["name"],
            item["repo"],
            item["version"],
            item["installed"],
            item["description"],
        )
        for item in packages
    ]


def search_packages(
    query: str,
    *,
    pacman_path: str | None = None,
    limit: int = 50,
) -> list[PackageInfo]:
    text = str(query or "").strip()
    if not text or len(text) > 200 or "\n" in text or "\r" in text:
        return []
    if text.startswith("-"):
        raise ValueError("search query cannot start with '-'")
    pacman = pacman_path or shutil.which("pacman")
    if not pacman:
        raise RuntimeError("pacman was not found on PATH")

    repo_result = subprocess.run(
        [pacman, "-Ss", text],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if repo_result.returncode not in (0, 1):
        detail = (repo_result.stderr or repo_result.stdout or "").strip()
        raise RuntimeError(
            detail
            or f"pacman -Ss exited with status {repo_result.returncode}"
        )
    merged: dict[str, PackageInfo] = {}
    order: list[str] = []
    if repo_result.returncode == 0:
        for item in parse_package_search_output(repo_result.stdout):
            if item.name not in merged:
                merged[item.name] = item
                order.append(item.name)
    try:
        local_result = subprocess.run(
            [pacman, "-Qs", text],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        local_result = None
    if local_result is not None and local_result.returncode in (0, 1):
        for item in parse_package_search_output(local_result.stdout):
            existing = merged.get(item.name)
            if existing is None:
                merged[item.name] = PackageInfo(
                    item.name,
                    "local",
                    item.version,
                    item.installed or item.version,
                    item.description,
                )
                order.append(item.name)
            elif not existing.installed:
                merged[item.name] = PackageInfo(
                    existing.name,
                    existing.repo,
                    existing.version,
                    item.installed or item.version,
                    existing.description or item.description,
                )
    results = [merged[name] for name in order]
    return results[: max(0, int(limit))]


def list_all_packages(pacman_path: str | None = None) -> list[PackageInfo]:
    """Return the full sync-repository catalog plus installed foreign packages."""
    pacman = pacman_path or shutil.which("pacman")
    if not pacman:
        raise RuntimeError("pacman was not found on PATH")
    repo_result = subprocess.run(
        [pacman, "-Ss", ""],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if repo_result.returncode not in (0, 1):
        detail = (repo_result.stderr or repo_result.stdout or "").strip()
        raise RuntimeError(
            detail
            or f"pacman -Ss exited with status {repo_result.returncode}"
        )
    merged: dict[str, PackageInfo] = {}
    if repo_result.returncode == 0:
        for item in parse_package_search_output(repo_result.stdout):
            if item.name not in merged:
                merged[item.name] = item
    try:
        local_result = subprocess.run(
            [pacman, "-Qm"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        local_result = None
    if local_result is not None and local_result.returncode in (0, 1):
        for raw in local_result.stdout.splitlines():
            parts = _ANSI_RE.sub("", raw).split()
            if len(parts) < 2:
                continue
            name, version = parts[0], parts[1]
            if name not in merged:
                merged[name] = PackageInfo(name, "local", version, version, "")
    return sorted(
        merged.values(), key=lambda item: (item.name.casefold(), item.name)
    )


def clear_cache_directory(path: Path | str) -> tuple[int, list[str]]:
    """Delete a cache directory's contents without following symlinks."""
    root = Path(path)
    if not root.exists() or root.is_symlink() or not root.is_dir():
        return 0, []
    freed = 0
    errors: list[str] = []
    try:
        entries = list(os.scandir(root))
    except OSError as exc:
        return 0, [str(exc)]
    for entry in entries:
        try:
            if entry.is_dir(follow_symlinks=False):
                size, _files = directory_size(entry.path)
                shutil.rmtree(entry.path)
                freed += size
            else:
                size = (
                    0
                    if entry.is_symlink()
                    else entry.stat(follow_symlinks=False).st_size
                )
                os.unlink(entry.path)
                freed += size
        except OSError as exc:
            errors.append(f"{entry.path}: {exc}")
    return freed, errors


def clear_aur_caches(paths: list[Path] | tuple[Path, ...]) -> tuple[int, list[str]]:
    freed = 0
    errors: list[str] = []
    for path in paths:
        removed, path_errors = clear_cache_directory(path)
        freed += removed
        errors.extend(path_errors)
    return freed, errors


