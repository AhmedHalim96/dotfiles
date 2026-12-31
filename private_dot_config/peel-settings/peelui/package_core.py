"""Constants, data models and shared helpers for package management."""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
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
ASKPASS_TOOLS = ("peel", "zenity", "yad")
SUDO_AUTH_TIMEOUT = 300.0
_PACKAGE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._+-]*$")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_UPDATE_LINE_RE = re.compile(
    r"^(\S+)\s+(\S+)\s+->\s+(\S+)(?:\s+\[[^\]]*\])?\s*$"
)
_SEARCH_HEADER_RE = re.compile(
    r"^(?P<repo>\S+)/(?P<name>\S+)\s+(?P<version>\S+)(?P<rest>.*)$"
)
_INSTALLED_MARKER_RE = re.compile(
    r"\[installed(?::\s*(?P<bracket>[^\]]+))?\]"
    r"|\((?:installed)(?::\s*(?P<paren>[^)]+))?\)",
    re.IGNORECASE,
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
    aur_helper: str | None = None
    aur_updates: tuple[UpdateInfo, ...] = ()
    aur_updates_error: str = ""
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


def _output_lines(text: str) -> list[str]:
    cleaned = _ANSI_RE.sub("", text or "").replace("\r", "\n")
    return [line.strip() for line in cleaned.splitlines() if line.strip()]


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


