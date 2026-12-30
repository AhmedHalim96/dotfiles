"""GTK-free package maintenance and management helpers.

The helpers inspect the pacman cache, orphaned packages, pinned versions,
available updates, the existing package prefetch service and update-reminder
timer, build safe argument lists for package-manager/systemd commands (with
pkexec for administrator rights) and clear AUR helper caches under
``~/.cache/yay`` and ``~/.cache/paru``.  No shell is used for package-manager
commands, and every mutating action is explicit.
"""

from __future__ import annotations

import codecs
import json
import os
import re
import selectors
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

PACMAN_CONF = Path("/etc/pacman.conf")
DEFAULT_PACMAN_CACHE_DIR = Path("/var/cache/pacman/pkg")
AUR_HELPERS = ("yay", "paru")
PACMAN_KEEP_CHOICES = (1, 2, 3)
AUTO_UPDATE_SERVICE = "paccache-download.service"
AUTO_UPDATE_TIMER = "paccache-download.timer"
AUTO_UPDATE_DROPIN = Path(
    "/etc/systemd/system/paccache-download.service.d/peel-auto-update.conf"
)
AUTO_UPDATE_MODES = ("download", "install")
AUTO_UPDATE_MODE_LABELS = {
    "download": "Download only",
    "install": "Download and install",
    "custom": "Custom schedule",
}
REMINDER_SERVICE = "peel-update-reminder.service"
REMINDER_TIMER = "peel-update-reminder.timer"
REMINDER_INTERVALS = (6, 12, 24, 72)
DEFAULT_REMINDER_INTERVAL = 24
DEFAULT_PACKAGE_PREFS = {
    "update_reminder": False,
    "reminder_interval_hours": DEFAULT_REMINDER_INTERVAL,
}
ASKPASS_TITLE = "Peel Settings - Administrator authentication"
ASKPASS_TOOLS = ("zenity", "yad")
SUDO_AUTH_TIMEOUT = 300.0
_PACKAGE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._+-]*$")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_UPDATE_LINE_RE = re.compile(r"^(\S+)\s+(\S+)\s+->\s+(\S+)\s*$")
_SEARCH_HEADER_RE = re.compile(
    r"^(\S+)/(\S+)\s+(\S+)"
    r"(?:\s+\([^)]*\))?"
    r"(?:\s+\[installed(?::\s*([^\]]+))?\])?"
    r"(?:\s+\([^)]*\))?\s*$"
)


@dataclass(frozen=True)
class CacheInfo:
    path: Path
    exists: bool
    bytes: int
    files: int


@dataclass(frozen=True)
class AurCache:
    helper: str
    path: Path
    bytes: int
    files: int


@dataclass(frozen=True)
class PackageInfo:
    name: str
    repo: str
    version: str
    installed: str
    description: str


@dataclass(frozen=True)
class UpdateInfo:
    name: str
    current: str
    available: str


@dataclass(frozen=True)
class AutoUpdateStatus:
    available: bool
    timer: str
    service: str
    timer_active: bool
    timer_enabled: bool
    service_active: bool
    mode: str
    last_run: str
    next_run: str
    detail: str
    error: str


@dataclass(frozen=True)
class ReminderStatus:
    enabled: bool
    interval_hours: int
    timer_active: bool
    timer_enabled: bool
    next_run: str
    last_run: str
    error: str


@dataclass(frozen=True)
class PackageStatus:
    pacman: str | None
    paccache: str | None
    pkexec: str | None
    cache_dirs: tuple[CacheInfo, ...]
    orphans: tuple[str, ...]
    orphans_error: str
    aur_caches: tuple[AurCache, ...]
    pinned: tuple[str, ...] = ()
    pinned_error: str = ""
    updates: tuple[UpdateInfo, ...] = ()
    updates_error: str = ""
    auto_update: AutoUpdateStatus | None = None
    reminder: ReminderStatus | None = None
    systemctl: str | None = None
    python3: str | None = None
    sudo: str | None = None
    askpass_tool: str | None = None

    @property
    def privileged(self) -> bool:
        """Whether privileged package commands can be authenticated."""
        return bool(self.pkexec or (self.sudo and self.askpass_tool))


@dataclass(frozen=True)
class ActionResult:
    ok: bool
    returncode: int
    message: str


# Inline privileged helpers run through pkexec.  They only touch fixed paths
# and validated package names passed as argv, never shell input.
IGNOREPKG_SCRIPT = r"""
import os
import re
import sys
import tempfile
from pathlib import Path

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._+-]*$")

conf = Path(sys.argv[1])
action = sys.argv[2]
names = sys.argv[3:]
if (
    action not in ("add", "remove")
    or not names
    or any(not NAME_RE.match(name) for name in names)
):
    print("invalid pin request", file=sys.stderr)
    raise SystemExit(2)
try:
    text = conf.read_text(encoding="utf-8")
except OSError as exc:
    print(str(exc), file=sys.stderr)
    raise SystemExit(1)
lines = text.splitlines(keepends=True)
in_options = False
ignore_indices = []
entries = []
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
if action == "add":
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
updated = "".join(lines)
fd, tmp_name = tempfile.mkstemp(dir=str(conf.parent), prefix=".pacman.conf.")
try:
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(updated)
    os.chmod(tmp_name, conf.stat().st_mode & 0o7777)
    os.replace(tmp_name, conf)
except BaseException:
    try:
        os.unlink(tmp_name)
    except OSError:
        pass
    raise
print(("Pinned " if action == "add" else "Unpinned ") + ", ".join(names))
"""

AUTO_UPDATE_MODE_SCRIPT = r"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

dropin = Path(sys.argv[1])
mode = sys.argv[2]
systemctl = sys.argv[3]
if mode not in ("download", "install"):
    print("invalid auto-update mode", file=sys.stderr)
    raise SystemExit(2)
if mode == "install":
    dropin.parent.mkdir(parents=True, exist_ok=True)
    content = (
        "# Generated by Peel Settings\n"
        "[Service]\n"
        "ExecStart=\n"
        "ExecStart=/usr/bin/pacman -Syu --noconfirm\n"
    )
    fd, tmp_name = tempfile.mkstemp(
        dir=str(dropin.parent), prefix=".peel-auto-update."
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, dropin)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
else:
    try:
        dropin.unlink()
    except FileNotFoundError:
        pass
    try:
        dropin.parent.rmdir()
    except OSError:
        pass
result = subprocess.run(
    [systemctl, "daemon-reload"], capture_output=True, text=True
)
if result.returncode != 0:
    sys.stderr.write(result.stderr or result.stdout or "daemon-reload failed")
    raise SystemExit(result.returncode)
if mode == "install":
    print("Automatic updates now download and install packages")
else:
    print("Automatic updates now only download packages")
"""


def _system_python() -> str:
    system = Path("/usr/bin/python3")
    if system.is_file():
        return str(system)
    return shutil.which("python3") or sys.executable


def find_askpass_tool() -> tuple[str, str] | None:
    """Return ``(name, path)`` for an installed graphical askpass tool."""
    for name in ASKPASS_TOOLS:
        path = shutil.which(name)
        if path:
            return name, path
    return None


def find_askpass_tool_path() -> str | None:
    found = find_askpass_tool()
    return found[1] if found else None


def askpass_helper_path(home: Path | str | None = None) -> Path:
    if home is None:
        root = Path(
            os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")
        )
    else:
        root = Path(home) / ".cache"
    return root / "peel-settings" / "askpass"


def askpass_helper_script(tool_name: str, tool_path: str) -> str:
    if tool_name == "yad":
        args = [
            tool_path,
            "--password",
            "--title",
            ASKPASS_TITLE,
            "--center",
            "--on-top",
        ]
    elif tool_name == "zenity":
        args = [
            tool_path,
            "--password",
            "--title",
            ASKPASS_TITLE,
            "--modal",
        ]
    else:
        raise ValueError(f"unsupported askpass tool: {tool_name!r}")
    command = " ".join(shlex.quote(arg) for arg in args)
    return (
        "#!/bin/sh\n"
        "# Generated by Peel Settings for sudo -A.\n"
        f"exec {command}\n"
    )


def ensure_askpass_helper(
    home: Path | str | None = None,
    *,
    tool_name: str | None = None,
    tool_path: str | None = None,
) -> Path | None:
    """Create a small executable wrapper for ``SUDO_ASKPASS``."""
    if tool_name is None or tool_path is None:
        found = find_askpass_tool()
        if found is None:
            return None
        tool_name, tool_path = found
    script = askpass_helper_script(tool_name, tool_path)
    target = askpass_helper_path(home)
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        existing = None
        if target.is_file() and not target.is_symlink():
            existing = target.read_text(encoding="utf-8")
        if existing != script:
            _atomic_write_text(target, script, mode=0o700)
        else:
            os.chmod(target, 0o700)
    except OSError:
        return None
    return target


def sudo_credentials_cached(sudo_path: str | None = None) -> bool:
    """Return whether sudo already has a valid cached credential."""
    sudo = sudo_path or shutil.which("sudo")
    if not sudo:
        return False
    try:
        result = subprocess.run(
            [sudo, "-n", "-v"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def summarize_sudo_auth_error(
    returncode: int, stdout: str = "", stderr: str = ""
) -> str:
    detail = " ".join(_output_lines(stderr) + _output_lines(stdout))
    folded = detail.casefold()
    if "no password was provided" in folded or "authentication cancelled" in folded:
        return "Authentication cancelled"
    if "incorrect password" in folded or "try again" in folded:
        return "Incorrect administrator password"
    if "not in the sudoers file" in folded or "may not run sudo" in folded:
        return "Administrator authentication is not permitted for this user"
    if (
        "no askpass program specified" in folded
        or "a terminal is required" in folded
    ):
        return "Administrator authentication requires a password prompt"
    lines = _output_lines(stderr) or _output_lines(stdout)
    if lines:
        return lines[-1]
    return f"Administrator authentication failed ({returncode})"


def authenticate_sudo(
    *,
    sudo_path: str | None = None,
    home: Path | str | None = None,
    askpass_path: Path | str | None = None,
    askpass_tool: str | None = None,
    timeout: float = SUDO_AUTH_TIMEOUT,
    on_output: Callable[[str], None] | None = None,
) -> ActionResult:
    """Establish a temporary sudo timestamp, prompting through askpass."""
    sudo = sudo_path or shutil.which("sudo")
    if not sudo:
        return ActionResult(False, 127, "sudo was not found on PATH")
    if sudo_credentials_cached(sudo):
        if on_output is not None:
            on_output("Using cached sudo credentials")
        return ActionResult(True, 0, "Administrator credentials cached")
    helper = Path(askpass_path) if askpass_path else None
    if helper is None:
        if askpass_tool:
            helper = ensure_askpass_helper(
                home,
                tool_name=Path(askpass_tool).name,
                tool_path=askpass_tool,
            )
        else:
            helper = ensure_askpass_helper(home)
    if helper is None or not helper.is_file():
        return ActionResult(
            False, 127, "No graphical password prompt is available"
        )
    if on_output is not None:
        on_output(
            "Waiting for administrator password "
            "(temporary sudo session)"
        )
    env = os.environ.copy()
    env["SUDO_ASKPASS"] = str(helper)
    try:
        result = subprocess.run(
            [sudo, "-A", "-v"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return ActionResult(False, 124, "Administrator authentication timed out")
    except OSError as exc:
        return ActionResult(False, 127, str(exc))
    if result.returncode == 0:
        return ActionResult(True, 0, "Administrator session authenticated")
    return ActionResult(
        False,
        result.returncode,
        summarize_sudo_auth_error(
            result.returncode, result.stdout, result.stderr
        ),
    )


class PrivilegeSession:
    """Reuse temporary sudo credentials, falling back to pkexec."""

    def __init__(
        self,
        *,
        sudo_path: str | None = None,
        pkexec_path: str | None = None,
        askpass_tool: str | None = None,
        home: Path | str | None = None,
    ):
        self.sudo_path = sudo_path
        self.pkexec_path = pkexec_path
        self.askpass_tool = askpass_tool
        self.home = home
        self._use_pkexec = False

    @property
    def sudo_available(self) -> bool:
        return bool(
            self.sudo_path and self.askpass_tool and not self._use_pkexec
        )

    @property
    def available(self) -> bool:
        return bool(self.sudo_available or self.pkexec_path)

    def _can_fallback(self, message: str) -> bool:
        folded = str(message or "").casefold()
        return any(
            fragment in folded
            for fragment in (
                "not permitted for this user",
                "requires a password prompt",
                "sudo was not found",
                "no graphical password prompt",
            )
        )

    def ensure_authenticated(
        self,
        *,
        timeout: float = SUDO_AUTH_TIMEOUT,
        on_output: Callable[[str], None] | None = None,
    ) -> ActionResult:
        if not self.sudo_available:
            if self.pkexec_path:
                return ActionResult(
                    True, 0, "Using pkexec for administrator authentication"
                )
            return ActionResult(
                False, 127, "Administrator authentication is unavailable"
            )
        result = authenticate_sudo(
            sudo_path=self.sudo_path,
            home=self.home,
            askpass_tool=self.askpass_tool,
            timeout=timeout,
            on_output=on_output,
        )
        if result.ok:
            return result
        if self._can_fallback(result.message) and self.pkexec_path:
            self._use_pkexec = True
            if on_output is not None:
                try:
                    on_output("sudo unavailable; falling back to pkexec")
                except Exception:  # noqa: BLE001 - progress must not fail
                    pass
            return ActionResult(
                True, 0, "Using pkexec for administrator authentication"
            )
        return result

    def _raw_command(self, command: list[str]) -> list[str]:
        if not command:
            return []
        if self.pkexec_path and command[0] == self.pkexec_path:
            return list(command[1:])
        if Path(str(command[0])).name == "pkexec":
            return list(command[1:])
        return list(command)

    def command(self, command: list[str]) -> list[str]:
        raw = self._raw_command(command)
        if self.sudo_available:
            return [self.sudo_path, "-n", "--", *raw]
        if self.pkexec_path:
            return [self.pkexec_path, *raw]
        return raw


def _normalize_package_names(packages: list[str] | tuple[str, ...] | str) -> list[str]:
    if isinstance(packages, str):
        values = [packages]
    else:
        values = list(packages)
    names: list[str] = []
    for value in values:
        name = validate_package_name(str(value).strip())
        if name not in names:
            names.append(name)
    if not names:
        raise ValueError("no packages specified")
    return names


def validate_package_name(name: str) -> str:
    cleaned = str(name or "").strip()
    if not cleaned or not _PACKAGE_NAME_RE.match(cleaned):
        raise ValueError(f"invalid package name: {name!r}")
    return cleaned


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
            repo, name, version, installed = match.groups()
            if installed is None and (
                "[installed]" in line or repo == "local"
            ):
                installed = version
            current = {
                "repo": repo,
                "name": name,
                "version": version,
                "installed": installed or "",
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


def build_paccache_command(
    keep: int,
    *,
    uninstalled: bool = False,
    paccache_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    if keep < 0 or (not uninstalled and keep < 1):
        raise ValueError("keep must be at least 1 unless removing uninstalled packages")
    program = paccache_path or "paccache"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-r"])
    if uninstalled:
        command.append("-u")
    command.extend(["-k", str(keep)])
    return command


def build_orphan_remove_command(
    orphans: list[str] | tuple[str, ...],
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    names = [str(name).strip() for name in orphans if str(name).strip()]
    if not names:
        raise ValueError("no orphaned packages to remove")
    invalid = [name for name in names if not _PACKAGE_NAME_RE.match(name)]
    if invalid:
        raise ValueError(
            "invalid package name(s): " + ", ".join(invalid[:5])
        )
    program = pacman_path or "pacman"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-Rns", "--noconfirm", *names])
    return command


def build_install_packages_command(
    packages: list[str] | tuple[str, ...] | str,
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    names = _normalize_package_names(packages)
    program = pacman_path or "pacman"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-S", "--needed", "--noconfirm", *names])
    return command


def build_install_package_command(
    package: str,
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    return build_install_packages_command(
        [package], pacman_path=pacman_path, pkexec_path=pkexec_path
    )


def build_uninstall_packages_command(
    packages: list[str] | tuple[str, ...] | str,
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    names = _normalize_package_names(packages)
    program = pacman_path or "pacman"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-Rns", "--noconfirm", *names])
    return command


def build_uninstall_package_command(
    package: str,
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    return build_uninstall_packages_command(
        [package], pacman_path=pacman_path, pkexec_path=pkexec_path
    )


def build_update_install_command(
    *,
    pacman_path: str | None = None,
    pkexec_path: str | None = None,
) -> list[str]:
    program = pacman_path or "pacman"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["-Su", "--noconfirm"])
    return command


def build_pin_packages_command(
    packages: list[str] | tuple[str, ...] | str,
    pinned: bool,
    *,
    conf_path: Path | str = PACMAN_CONF,
    pkexec_path: str | None = None,
    python_path: str | None = None,
) -> list[str]:
    names = _normalize_package_names(packages)
    program = python_path or _system_python()
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(
        [
            "-I",
            "-c",
            IGNOREPKG_SCRIPT,
            str(conf_path),
            "add" if pinned else "remove",
            *names,
        ]
    )
    return command


def build_pin_command(
    package: str,
    pinned: bool,
    *,
    conf_path: Path | str = PACMAN_CONF,
    pkexec_path: str | None = None,
    python_path: str | None = None,
) -> list[str]:
    return build_pin_packages_command(
        [package],
        pinned,
        conf_path=conf_path,
        pkexec_path=pkexec_path,
        python_path=python_path,
    )


def build_auto_update_mode_command(
    mode: str,
    *,
    dropin_path: Path | str = AUTO_UPDATE_DROPIN,
    pkexec_path: str | None = None,
    python_path: str | None = None,
    systemctl_path: str | None = None,
) -> list[str]:
    if mode not in AUTO_UPDATE_MODES:
        raise ValueError(f"invalid auto-update mode: {mode!r}")
    program = python_path or _system_python()
    systemctl = systemctl_path or "/usr/bin/systemctl"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(
        [
            "-I",
            "-c",
            AUTO_UPDATE_MODE_SCRIPT,
            str(dropin_path),
            mode,
            systemctl,
        ]
    )
    return command


def build_auto_update_schedule_command(
    enabled: bool,
    *,
    pkexec_path: str | None = None,
    systemctl_path: str | None = None,
) -> list[str]:
    program = systemctl_path or "systemctl"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["enable" if enabled else "disable", "--now", AUTO_UPDATE_TIMER])
    return command


def build_auto_update_run_command(
    *,
    pkexec_path: str | None = None,
    systemctl_path: str | None = None,
) -> list[str]:
    program = systemctl_path or "systemctl"
    command = [pkexec_path, program] if pkexec_path else [program]
    command.extend(["start", AUTO_UPDATE_SERVICE])
    return command


def _output_lines(text: str) -> list[str]:
    cleaned = _ANSI_RE.sub("", text or "").replace("\r", "\n")
    return [line.strip() for line in cleaned.splitlines() if line.strip()]


def summarize_command_result(
    returncode: int, stdout: str = "", stderr: str = ""
) -> str:
    stdout_lines = _output_lines(stdout)
    stderr_lines = _output_lines(stderr)
    if returncode == 0:
        lines = stdout_lines or stderr_lines
        for line in reversed(lines):
            folded = line.casefold()
            if folded.startswith("finished") or "packages removed" in folded:
                return line
        return lines[-1] if lines else "Completed"
    detail = " ".join(stderr_lines or stdout_lines)
    folded = detail.casefold()
    if "request dismissed" in folded or "authentication cancelled" in folded:
        return "Authentication cancelled"
    if "not authorized" in folded:
        return "Administrator authentication was not authorized"
    if stderr_lines:
        return stderr_lines[-1]
    if stdout_lines:
        return stdout_lines[-1]
    return f"Command failed with exit code {returncode}"


def format_command_for_progress(command: list[str]) -> str:
    """Return a readable single-line command preview for progress output."""
    parts: list[str] = []
    for arg in command:
        if arg == IGNOREPKG_SCRIPT:
            parts.append("<IgnorePkg helper>")
        elif len(arg) > 200 or "\n" in arg:
            parts.append("<inline helper>")
        else:
            parts.append(shlex.quote(arg))
    return " ".join(parts)


def run_command_streaming(
    command: list[str],
    timeout: float = 600.0,
    *,
    cwd: Path | str | None = None,
    on_output: Callable[[str], None] | None = None,
) -> ActionResult:
    """Run a command, streaming cleaned output lines to ``on_output``."""
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=str(cwd) if cwd is not None else None,
        )
    except OSError as exc:
        return ActionResult(False, 127, str(exc))

    def emit(line: str) -> None:
        cleaned = _ANSI_RE.sub("", line).strip()
        if not cleaned or on_output is None:
            return
        try:
            on_output(cleaned)
        except Exception:  # noqa: BLE001 - progress reporting must not fail
            pass

    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    output_parts: list[str] = []
    pending = ""
    deadline = time.monotonic() + timeout if timeout and timeout > 0 else None
    timed_out = False
    selector = selectors.DefaultSelector()
    assert process.stdout is not None
    selector.register(process.stdout, selectors.EVENT_READ)
    try:
        while True:
            wait = None
            if deadline is not None:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    timed_out = True
                    break
            if not selector.select(wait):
                continue
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                break
            text = decoder.decode(chunk)
            if not text:
                continue
            output_parts.append(text)
            pending += text
            segments = re.split(r"[\r\n]", pending)
            pending = segments.pop()
            for segment in segments:
                emit(segment)
        if not timed_out:
            remaining = (
                None
                if deadline is None
                else max(0.0, deadline - time.monotonic())
            )
            try:
                process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                timed_out = True
        if timed_out:
            process.kill()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            emit("Command timed out")
            return ActionResult(False, 124, "Command timed out")
        tail = decoder.decode(b"", final=True) + pending
        for segment in re.split(r"[\r\n]+", tail):
            emit(segment)
        combined = "".join(output_parts)
        return ActionResult(
            process.returncode == 0,
            process.returncode,
            summarize_command_result(process.returncode, combined, ""),
        )
    finally:
        selector.close()
        if process.stdout is not None:
            process.stdout.close()
        if process.poll() is None:
            process.kill()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass


def run_command(
    command: list[str],
    timeout: float = 600.0,
    *,
    cwd: Path | str | None = None,
    on_output: Callable[[str], None] | None = None,
) -> ActionResult:
    if on_output is not None:
        return run_command_streaming(
            command,
            timeout,
            cwd=cwd,
            on_output=on_output,
        )
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "timeout": timeout,
    }
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    try:
        result = subprocess.run(command, **kwargs)
    except subprocess.TimeoutExpired:
        return ActionResult(False, 124, "Command timed out")
    except OSError as exc:
        return ActionResult(False, 127, str(exc))
    return ActionResult(
        result.returncode == 0,
        result.returncode,
        summarize_command_result(result.returncode, result.stdout, result.stderr),
    )


def format_systemd_time(value: str) -> str:
    text = " ".join(str(value or "").split())
    if not text or text in ("n/a", "0"):
        return ""
    match = re.match(
        r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+"
        r"(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}):\d{2}\s*(.*)$",
        text,
    )
    if match:
        suffix = f" {match.group(3)}" if match.group(3) else ""
        return f"{match.group(1)} {match.group(2)}{suffix}"
    match = re.match(
        r"^(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)min\s*)?"
        r"(?:(\d+(?:\.\d+)?)s)?$",
        text,
    )
    if match and any(match.groups()):
        days, hours, minutes, seconds = match.groups()
        parts = []
        if days:
            parts.append(f"{days}d")
        if hours:
            parts.append(f"{hours}h")
        if minutes:
            parts.append(f"{minutes}min")
        if not parts and seconds:
            parts.append(f"{int(float(seconds))}s")
        return "in " + " ".join(parts)
    return text


def _systemctl_show(
    systemctl: str, unit: str, *, user: bool = False
) -> dict[str, str]:
    command = [systemctl]
    if user:
        command.append("--user")
    command.extend(
        [
            "show",
            unit,
            "-p",
            "LoadState",
            "-p",
            "ActiveState",
            "-p",
            "UnitFileState",
            "-p",
            "NextElapseUSecRealtime",
            "-p",
            "NextElapseUSecMonotonic",
            "-p",
            "LastTriggerUSec",
            "-p",
            "ExecStart",
            "-p",
            "Result",
            "-p",
            "ExecMainStatus",
        ]
    )
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            detail or f"systemctl show {unit} exited with status {result.returncode}"
        )
    props: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        props[key.strip()] = value.strip()
    return props


def collect_auto_update_status(
    systemctl_path: str | None = None,
    *,
    dropin_path: Path | str = AUTO_UPDATE_DROPIN,
) -> AutoUpdateStatus:
    systemctl = (
        shutil.which("systemctl")
        if systemctl_path is None
        else (systemctl_path or None)
    )
    if not systemctl:
        return AutoUpdateStatus(
            False,
            AUTO_UPDATE_TIMER,
            AUTO_UPDATE_SERVICE,
            False,
            False,
            False,
            "unknown",
            "",
            "",
            "",
            "systemctl was not found on PATH",
        )
    try:
        timer = _systemctl_show(systemctl, AUTO_UPDATE_TIMER)
        service = _systemctl_show(systemctl, AUTO_UPDATE_SERVICE)
    except Exception as exc:  # noqa: BLE001 - reported in the UI
        return AutoUpdateStatus(
            False,
            AUTO_UPDATE_TIMER,
            AUTO_UPDATE_SERVICE,
            False,
            False,
            False,
            "unknown",
            "",
            "",
            "",
            str(exc),
        )
    available = (
        timer.get("LoadState", "not-found") != "not-found"
        or service.get("LoadState", "not-found") != "not-found"
    )
    if not available:
        return AutoUpdateStatus(
            False,
            AUTO_UPDATE_TIMER,
            AUTO_UPDATE_SERVICE,
            False,
            False,
            False,
            "unknown",
            "",
            "",
            "",
            f"{AUTO_UPDATE_TIMER} was not found",
        )

    dropin = Path(dropin_path)
    mode = "custom"
    try:
        dropin_text = dropin.read_text(encoding="utf-8")
    except OSError:
        dropin_text = ""
    if dropin_text:
        if "-Syuw" in dropin_text:
            mode = "download"
        elif "-Syu" in dropin_text:
            mode = "install"
    if mode == "custom":
        exec_start = service.get("ExecStart", "")
        if "-Syuw" in exec_start:
            mode = "download"
        elif "-Syu" in exec_start:
            mode = "install"

    last_run = format_systemd_time(timer.get("LastTriggerUSec", ""))
    next_run = format_systemd_time(
        timer.get("NextElapseUSecRealtime", "")
        or timer.get("NextElapseUSecMonotonic", "")
    )
    result_state = service.get("Result", "")
    main_status = service.get("ExecMainStatus", "")
    detail = ""
    if result_state and result_state not in ("success",):
        detail = f"last run: {result_state}"
    elif main_status and main_status not in ("0", ""):
        detail = f"last run exit {main_status}"
    return AutoUpdateStatus(
        True,
        AUTO_UPDATE_TIMER,
        AUTO_UPDATE_SERVICE,
        timer.get("ActiveState") == "active",
        timer.get("UnitFileState") == "enabled",
        service.get("ActiveState") == "active",
        mode,
        last_run,
        next_run,
        detail,
        "",
    )


def reminder_config_path(home: Path | str | None = None) -> Path:
    base = Path.home() if home is None else Path(home)
    return base / ".config/peel/packages.json"


def read_package_prefs(path: Path | str | None = None) -> dict:
    target = Path(path) if path is not None else reminder_config_path()
    prefs = dict(DEFAULT_PACKAGE_PREFS)
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return prefs
    if not isinstance(loaded, dict):
        return prefs
    if isinstance(loaded.get("update_reminder"), bool):
        prefs["update_reminder"] = loaded["update_reminder"]
    interval = loaded.get("reminder_interval_hours")
    if isinstance(interval, int) and not isinstance(interval, bool):
        if interval in REMINDER_INTERVALS:
            prefs["reminder_interval_hours"] = interval
    return prefs


def _atomic_write_text(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}."
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write_package_prefs(
    path: Path | str | None,
    *,
    enabled: bool,
    interval_hours: int,
) -> Path:
    if interval_hours not in REMINDER_INTERVALS:
        raise ValueError(f"invalid reminder interval: {interval_hours!r}")
    target = Path(path) if path is not None else reminder_config_path()
    existing: dict = {}
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            existing = loaded
    except (OSError, ValueError):
        pass
    existing["update_reminder"] = bool(enabled)
    existing["reminder_interval_hours"] = int(interval_hours)
    _atomic_write_text(
        target, json.dumps(existing, indent=2, sort_keys=True) + "\n"
    )
    return target


def reminder_unit_paths(home: Path | str | None = None) -> tuple[Path, Path]:
    base = Path.home() if home is None else Path(home)
    unit_dir = base / ".config/systemd/user"
    return unit_dir / REMINDER_SERVICE, unit_dir / REMINDER_TIMER


def reminder_service_text() -> str:
    return "\n".join(
        [
            "# Generated by Peel Settings",
            "# Do not edit by hand: your changes will be overwritten.",
            "[Unit]",
            "Description=Peel package update reminder",
            "After=graphical-session.target",
            "",
            "[Service]",
            "Type=oneshot",
            "WorkingDirectory=%h/.config/peel-settings",
            "ExecStart=/usr/bin/python3 -m peel.update_reminder",
            "Environment=PYTHONUNBUFFERED=1",
            "",
        ]
    )


def reminder_timer_text(interval_hours: int) -> str:
    if interval_hours not in REMINDER_INTERVALS:
        raise ValueError(f"invalid reminder interval: {interval_hours!r}")
    return "\n".join(
        [
            "# Generated by Peel Settings",
            "# Do not edit by hand: your changes will be overwritten.",
            "[Unit]",
            "Description=Remind about available package updates",
            "",
            "[Timer]",
            "OnBootSec=15min",
            f"OnUnitActiveSec={int(interval_hours)}h",
            "Persistent=true",
            "",
            "[Install]",
            "WantedBy=timers.target",
            "",
        ]
    )


def write_reminder_units(
    home: Path | str | None, interval_hours: int
) -> tuple[Path, Path]:
    service_path, timer_path = reminder_unit_paths(home)
    _atomic_write_text(service_path, reminder_service_text())
    _atomic_write_text(timer_path, reminder_timer_text(interval_hours))
    return service_path, timer_path


def remove_reminder_units(home: Path | str | None) -> None:
    for path in reminder_unit_paths(home):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def collect_reminder_status(
    home: Path | str | None = None,
    systemctl_path: str | None = None,
) -> ReminderStatus:
    prefs = read_package_prefs(reminder_config_path(home))
    enabled = bool(prefs["update_reminder"])
    interval = int(prefs["reminder_interval_hours"])
    systemctl = (
        shutil.which("systemctl")
        if systemctl_path is None
        else (systemctl_path or None)
    )
    if not systemctl:
        return ReminderStatus(
            enabled,
            interval,
            False,
            False,
            "",
            "",
            "systemctl was not found on PATH",
        )
    try:
        props = _systemctl_show(systemctl, REMINDER_TIMER, user=True)
    except Exception as exc:  # noqa: BLE001 - reported in the UI
        return ReminderStatus(
            enabled, interval, False, False, "", "", str(exc)
        )
    if props.get("LoadState", "not-found") == "not-found":
        return ReminderStatus(enabled, interval, False, False, "", "", "")
    return ReminderStatus(
        enabled,
        interval,
        props.get("ActiveState") == "active",
        props.get("UnitFileState") == "enabled",
        format_systemd_time(
            props.get("NextElapseUSecRealtime", "")
            or props.get("NextElapseUSecMonotonic", "")
        ),
        format_systemd_time(props.get("LastTriggerUSec", "")),
        "",
    )


def configure_reminder(
    home: Path | str | None,
    *,
    enabled: bool,
    interval_hours: int,
    systemctl_path: str | None = None,
    prefs_path: Path | str | None = None,
) -> ActionResult:
    if interval_hours not in REMINDER_INTERVALS:
        return ActionResult(False, 2, "Invalid reminder interval")
    path = (
        Path(prefs_path)
        if prefs_path is not None
        else reminder_config_path(home)
    )
    systemctl = (
        shutil.which("systemctl")
        if systemctl_path is None
        else (systemctl_path or None)
    )
    service_path, timer_path = reminder_unit_paths(home)
    had_units = service_path.exists() or timer_path.exists()
    if not enabled:
        if timer_path.exists():
            if not systemctl:
                return ActionResult(False, 127, "systemctl was not found on PATH")
            result = run_command(
                [systemctl, "--user", "disable", "--now", REMINDER_TIMER],
                timeout=30,
            )
            if not result.ok:
                return result
        remove_reminder_units(home)
        if had_units and systemctl:
            run_command([systemctl, "--user", "daemon-reload"], timeout=15)
        write_package_prefs(
            path, enabled=False, interval_hours=interval_hours
        )
        return ActionResult(True, 0, "Update reminders disabled")

    if not systemctl:
        return ActionResult(False, 127, "systemctl was not found on PATH")
    write_reminder_units(home, interval_hours)
    steps = [
        [systemctl, "--user", "daemon-reload"],
        [systemctl, "--user", "enable", "--now", REMINDER_TIMER],
        [systemctl, "--user", "restart", REMINDER_TIMER],
    ]
    for command in steps:
        result = run_command(command, timeout=30)
        if not result.ok:
            remove_reminder_units(home)
            run_command([systemctl, "--user", "daemon-reload"], timeout=15)
            return result
    write_package_prefs(path, enabled=True, interval_hours=interval_hours)
    return ActionResult(True, 0, "Update reminders enabled")


def format_update_reminder(
    updates: tuple[UpdateInfo, ...] | list[UpdateInfo], *, test: bool = False
) -> tuple[str, str]:
    count = len(updates)
    if not count:
        if test:
            return (
                "No package updates pending",
                "Your system is up to date.",
            )
        return "", ""
    noun = "update" if count == 1 else "updates"
    title = f"{count} package {noun} available"
    names = [
        f"{item.name} {item.current} → {item.available}"
        for item in updates[:5]
    ]
    if count > 5:
        names.append(f"and {count - 5} more")
    body = ", ".join(names)
    body += ". Open Peel Settings → System → Packages to review and install."
    return title, body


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


def collect_status(
    *,
    conf_path: Path | str = PACMAN_CONF,
    home: Path | str | None = None,
    pacman_path: str | None = None,
    paccache_path: str | None = None,
    pkexec_path: str | None = None,
    systemctl_path: str | None = None,
    dropin_path: Path | str = AUTO_UPDATE_DROPIN,
    sudo_path: str | None = None,
    askpass_tool: str | None = None,
) -> PackageStatus:
    pacman = (
        shutil.which("pacman") if pacman_path is None else (pacman_path or None)
    )
    paccache = (
        shutil.which("paccache")
        if paccache_path is None
        else (paccache_path or None)
    )
    pkexec = (
        shutil.which("pkexec") if pkexec_path is None else (pkexec_path or None)
    )
    systemctl = (
        shutil.which("systemctl")
        if systemctl_path is None
        else (systemctl_path or None)
    )
    sudo = (
        shutil.which("sudo") if sudo_path is None else (sudo_path or None)
    )
    askpass = (
        find_askpass_tool_path()
        if askpass_tool is None
        else (askpass_tool or None)
    )

    cache_dirs: list[CacheInfo] = []
    for path in read_pacman_cache_dirs(conf_path):
        exists = path.is_dir() and not path.is_symlink()
        size, files = directory_size(path) if exists else (0, 0)
        cache_dirs.append(CacheInfo(path, exists, size, files))

    if pacman:
        try:
            orphans = tuple(list_orphans(pacman))
            orphans_error = ""
        except Exception as exc:  # noqa: BLE001 - reported in the UI
            orphans = ()
            orphans_error = str(exc)
        try:
            updates = tuple(list_updates(pacman))
            updates_error = ""
        except Exception as exc:  # noqa: BLE001 - reported in the UI
            updates = ()
            updates_error = str(exc)
    else:
        orphans = ()
        orphans_error = "pacman was not found on PATH"
        updates = ()
        updates_error = "pacman was not found on PATH"

    try:
        pinned = tuple(read_pinned_packages(conf_path))
        pinned_error = ""
    except Exception as exc:  # noqa: BLE001 - reported in the UI
        pinned = ()
        pinned_error = str(exc)

    aur_caches = tuple(
        AurCache(helper, path, *directory_size(path))
        for helper, path in aur_cache_paths(home)
    )
    auto_update = collect_auto_update_status(
        systemctl, dropin_path=dropin_path
    )
    reminder = collect_reminder_status(home, systemctl)
    return PackageStatus(
        pacman=pacman,
        paccache=paccache,
        pkexec=pkexec,
        cache_dirs=tuple(cache_dirs),
        orphans=orphans,
        orphans_error=orphans_error,
        aur_caches=aur_caches,
        pinned=pinned,
        pinned_error=pinned_error,
        updates=updates,
        updates_error=updates_error,
        auto_update=auto_update,
        reminder=reminder,
        systemctl=systemctl,
        python3=_system_python(),
        sudo=sudo,
        askpass_tool=askpass,
    )
