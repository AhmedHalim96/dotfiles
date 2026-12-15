#!/usr/bin/env python3
"""Root side of Peel Settings' SDDM and Limine integration.

The unprivileged app writes a small, fixed set of files below
``/home/ahmed/.local/share/peel-settings/system`` and then touches ``ready``.
This helper is started by ``peel-system-sync.path`` and mirrors only those
fixed filenames into the system theme and boot configuration. It never
executes generated content and refuses symlinked or foreign-owned staging
files.
"""

from __future__ import annotations

import json
import os
import pwd
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

TARGET_USER = "ahmed"
TARGET_HOME = Path("/home/ahmed")
STAGE = TARGET_HOME / ".local/share/peel-settings/system"

SDDM_SOURCE = Path("/usr/share/sddm/themes/sddm-astronaut-theme")
SDDM_THEME = Path("/usr/share/sddm/themes/peel-astronaut")
SDDM_DROPIN = Path("/etc/sddm.conf.d/20-peel.conf")
SDDM_CONF = Path("/etc/sddm.conf")
SDDM_CONF_BACKUP = Path("/etc/sddm.conf.peel-backup")
SDDM_CONF_ABSENT = Path("/etc/sddm.conf.peel-absent")

LIMINE_DIR = Path("/boot/EFI/limine")
LIMINE_CONF = LIMINE_DIR / "limine.conf"
LIMINE_BACKUP = LIMINE_DIR / "limine.conf.peel-backup"
LIMINE_IMAGE = LIMINE_DIR / "bg.jpg"

STATUS_FILE = Path("/var/lib/peel-settings/system-sync.json")
MAX_TEXT = 1 << 20
MAX_IMAGE = 64 << 20
SDDM_STATIC = ("Main.qml", "Components", "Assets", "Fonts", "LICENSE")
PALETTE_KEYS = {
    "INTERFACE_BRANDING_COLOUR",
    "INTERFACE_HELP_COLOUR",
    "INTERFACE_HELP_COLOUR_BRIGHT",
    "TERM_BACKGROUND",
    "TERM_FOREGROUND",
}


def log(message: str) -> None:
    print(f"peel-system-sync: {message}", file=sys.stderr, flush=True)


def target_uid() -> int:
    return pwd.getpwnam(TARGET_USER).pw_uid


def _owned_regular(path: Path, limit: int, uid: int) -> bytes:
    """Read a regular file owned by TARGET_USER without following a symlink."""
    try:
        info = os.stat(path, follow_symlinks=False)
    except OSError as exc:
        raise RuntimeError(f"{path}: {exc}") from exc
    if not stat.S_ISREG(info.st_mode):
        raise RuntimeError(f"{path}: not a regular file")
    if info.st_uid != uid:
        raise RuntimeError(f"{path}: not owned by {TARGET_USER}")
    if info.st_size > limit:
        raise RuntimeError(f"{path}: file is too large")

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise RuntimeError(f"{path}: {exc}") from exc
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or opened.st_uid != uid:
            raise RuntimeError(f"{path}: changed while reading")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            data = handle.read(limit + 1)
    finally:
        os.close(descriptor)
    if len(data) > limit:
        raise RuntimeError(f"{path}: file is too large")
    return data


def read_text(path: Path, uid: int) -> str:
    try:
        return _owned_regular(path, MAX_TEXT, uid).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{path}: not UTF-8") from exc


def read_image(path: Path, uid: int) -> bytes:
    data = _owned_regular(path, MAX_IMAGE, uid)
    if not data.startswith(b"\xff\xd8\xff"):
        raise RuntimeError(f"{path}: not a JPEG")
    return data


def read_stage(
    uid: int,
) -> tuple[int, dict, dict[str, str], dict[str, bytes]]:
    try:
        stage_info = os.stat(STAGE, follow_symlinks=False)
    except OSError as exc:
        raise RuntimeError(f"{STAGE}: {exc}") from exc
    if not stat.S_ISDIR(stage_info.st_mode) or stage_info.st_uid != uid:
        raise RuntimeError(f"{STAGE}: not a {TARGET_USER} directory")
    if stage_info.st_mode & 0o022:
        raise RuntimeError(f"{STAGE}: group/world writable")

    ready = read_text(STAGE / "ready", uid).strip()
    try:
        ready_revision = int(ready)
    except ValueError as exc:
        raise RuntimeError("ready: invalid revision") from exc

    try:
        manifest = json.loads(read_text(STAGE / "manifest.json", uid))
    except json.JSONDecodeError as exc:
        raise RuntimeError("manifest.json: invalid JSON") from exc
    if not isinstance(manifest, dict):
        raise RuntimeError("manifest.json: not an object")
    if manifest.get("revision") != ready_revision:
        raise RuntimeError("ready and manifest revisions differ")
    flags = {
        "sddm": manifest.get("sddm") is True,
        "limine": manifest.get("limine") is True,
    }

    files = {
        "sddm_conf": read_text(STAGE / "sddm/peel.conf", uid),
        "sddm_metadata": read_text(STAGE / "sddm/metadata.desktop", uid),
        "limine_keys": read_text(STAGE / "limine/keys.conf", uid),
    }
    images: dict[str, bytes] = {}
    for key, relative in (("sddm", "sddm/background.jpg"), ("limine", "limine/bg.jpg")):
        path = STAGE / relative
        try:
            os.lstat(path)
        except FileNotFoundError:
            continue
        images[key] = read_image(path, uid)
    return ready_revision, flags, files, images


def atomic_write(destination: Path, data: bytes, mode: int = 0o644) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(
        prefix=f".{destination.name}.", dir=str(destination.parent)
    )
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, destination)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def copy_static_theme() -> None:
    if not (SDDM_SOURCE / "Main.qml").is_file():
        raise RuntimeError(f"{SDDM_SOURCE}: Astronaut theme is not installed")
    SDDM_THEME.mkdir(parents=True, exist_ok=True)
    for name in SDDM_STATIC:
        source = SDDM_SOURCE / name
        destination = SDDM_THEME / name
        if source.is_dir():
            shutil.copytree(source, destination, dirs_exist_ok=True)
        elif source.is_file():
            shutil.copy2(source, destination)


def update_sddm_conf(text: str, theme: str) -> str:
    """Set [Theme] Current while preserving the rest of /etc/sddm.conf."""
    lines = text.splitlines()
    output: list[str] = []
    section: str | None = None
    first_theme_seen = False
    first_theme_end: int | None = None
    replaced = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if section == "Theme" and first_theme_seen and first_theme_end is None:
                first_theme_end = len(output)
            section = stripped[1:-1].strip()
            output.append(line)
            if section == "Theme":
                first_theme_seen = True
            continue
        if (
            section == "Theme"
            and not stripped.startswith(("#", ";"))
            and "=" in stripped
        ):
            key = stripped.partition("=")[0].strip()
            if key == "Current":
                indent = line[: len(line) - len(line.lstrip())]
                output.append(f"{indent}Current={theme}")
                replaced = True
                continue
        output.append(line)

    if not replaced:
        value = f"Current={theme}"
        if first_theme_seen:
            position = first_theme_end if first_theme_end is not None else len(output)
            output.insert(position, value)
        else:
            if output and output[-1].strip():
                output.append("")
            output.extend(["[Theme]", value])
    return "\n".join(output).rstrip("\n") + "\n"


def select_sddm_conf(enabled: bool) -> None:
    """SDDM reads /etc/sddm.conf after sddm.conf.d, so select the theme there."""
    if not enabled:
        if SDDM_CONF_BACKUP.is_file():
            mode = stat.S_IMODE(SDDM_CONF_BACKUP.stat().st_mode)
            atomic_write(SDDM_CONF, SDDM_CONF_BACKUP.read_bytes(), mode)
            SDDM_CONF_BACKUP.unlink()
            log("restored /etc/sddm.conf")
        elif SDDM_CONF_ABSENT.exists():
            try:
                SDDM_CONF.unlink()
            except FileNotFoundError:
                pass
            SDDM_CONF_ABSENT.unlink()
            log("removed generated /etc/sddm.conf")
        return

    if not SDDM_CONF_BACKUP.exists() and not SDDM_CONF_ABSENT.exists():
        if SDDM_CONF.is_file():
            shutil.copy2(SDDM_CONF, SDDM_CONF_BACKUP)
        else:
            atomic_write(SDDM_CONF_ABSENT, b"")

    if SDDM_CONF.is_file():
        original = SDDM_CONF.read_text(encoding="utf-8")
        mode = stat.S_IMODE(SDDM_CONF.stat().st_mode)
    else:
        original = ""
        mode = 0o644
    updated = update_sddm_conf(original, "peel-astronaut")
    if not SDDM_CONF.is_file() or updated != original:
        atomic_write(SDDM_CONF, updated.encode("utf-8"), mode)
        log("selected peel-astronaut in /etc/sddm.conf")


def sync_sddm(
    enabled: bool, files: dict[str, str], images: dict[str, bytes]
) -> None:
    if not enabled:
        try:
            SDDM_DROPIN.unlink()
            log("removed the Peel SDDM drop-in")
        except FileNotFoundError:
            pass
        select_sddm_conf(False)
        return

    copy_static_theme()
    atomic_write(
        SDDM_THEME / "Themes/peel.conf",
        files["sddm_conf"].encode("utf-8"),
    )
    atomic_write(
        SDDM_THEME / "metadata.desktop",
        files["sddm_metadata"].encode("utf-8"),
    )
    if "sddm" in images:
        atomic_write(
            SDDM_THEME / "Backgrounds/peel.jpg",
            images["sddm"],
        )
    atomic_write(
        SDDM_DROPIN,
        b"[Theme]\nCurrent=peel-astronaut\n",
    )
    select_sddm_conf(True)
    log("updated the Peel Astronaut SDDM theme")


def parse_limine_keys(text: str) -> dict[str, str]:
    keys: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise RuntimeError(f"keys.conf: invalid line: {raw_line}")
        key, value = (part.strip() for part in line.split(":", 1))
        if key not in PALETTE_KEYS:
            raise RuntimeError(f"keys.conf: unexpected key {key}")
        keys[key] = value
    if not keys:
        raise RuntimeError("keys.conf: no palette keys")
    return keys


def first_entry_index(lines: list[str]) -> int:
    for index, line in enumerate(lines):
        if line.startswith("/") or line.startswith("${"):
            return index
    return len(lines)


def update_limine(text: str, keys: dict[str, str]) -> str:
    """Replace only managed top-level keys, preserving entries and comments."""
    lines = text.splitlines()
    entry = first_entry_index(lines)
    manageable = lines[:entry]
    seen: set[str] = set()
    output: list[str] = []
    pattern = {key: key for key in keys}

    for line in manageable:
        stripped = line.lstrip()
        matched = None
        if line == stripped:
            for key in pattern:
                if stripped.startswith(key) and len(stripped) > len(key):
                    if stripped[len(key)].isspace() or stripped[len(key)] in ":=":
                        matched = key
                        break
        if matched is None:
            output.append(line)
            continue
        if matched in seen:
            continue
        output.append(f"{matched}: {keys[matched]}")
        seen.add(matched)

    missing = [f"{key}: {value}" for key, value in keys.items() if key not in seen]
    if missing:
        while output and not output[-1].strip():
            output.pop()
        output.extend(missing)
        output.append("")
    output.extend(lines[entry:])
    return "\n".join(output).rstrip() + "\n"


def sync_limine(enabled: bool, keys_text: str, image: bytes | None) -> None:
    if not LIMINE_CONF.is_file():
        raise RuntimeError(f"{LIMINE_CONF}: not found")

    if not enabled:
        if LIMINE_BACKUP.is_file():
            atomic_write(LIMINE_CONF, LIMINE_BACKUP.read_bytes())
            LIMINE_BACKUP.unlink()
            log("restored the original Limine configuration")
        return

    if not LIMINE_BACKUP.exists():
        shutil.copy2(LIMINE_CONF, LIMINE_BACKUP)

    if image is not None:
        atomic_write(LIMINE_IMAGE, image)
    elif not LIMINE_IMAGE.is_file():
        raise RuntimeError(f"{LIMINE_IMAGE}: no wallpaper available")

    keys = parse_limine_keys(keys_text)
    keys.setdefault("WALLPAPER", "boot():/EFI/limine/bg.jpg")
    original = LIMINE_CONF.read_text(encoding="utf-8")
    updated = update_limine(original, keys)
    if updated != original:
        atomic_write(LIMINE_CONF, updated.encode("utf-8"))
        log("updated the Limine palette")
    else:
        log("Limine palette is unchanged")


def write_status(revision: int, flags: dict, errors: list[str]) -> None:
    payload = {
        "revision": revision,
        "time": int(time.time()),
        "sddm": flags.get("sddm", False),
        "limine": flags.get("limine", False),
        "errors": errors,
    }
    STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(
        STATUS_FILE,
        (json.dumps(payload, indent=2) + "\n").encode("utf-8"),
    )


def main() -> int:
    uid = target_uid()
    try:
        revision, flags, files, images = read_stage(uid)
    except (OSError, RuntimeError) as exc:
        log(str(exc))
        return 1

    errors: list[str] = []
    for name, action in (
        ("SDDM", lambda: sync_sddm(flags["sddm"], files, images)),
        (
            "Limine",
            lambda: sync_limine(
                flags["limine"], files["limine_keys"], images.get("limine")
            ),
        ),
    ):
        try:
            action()
        except (OSError, RuntimeError) as exc:
            errors.append(f"{name}: {exc}")
            log(f"{name}: {exc}")

    try:
        write_status(revision, flags, errors)
    except OSError as exc:
        log(f"could not write status: {exc}")

    if errors:
        return 1
    log(f"revision {revision} applied")
    return 0


if __name__ == "__main__":
    sys.exit(main())
