"""Build and register the Peel Page Theme Floorp extension.

The extension is a locally built unsigned XPI containing the vendored Dark
Reader API bundle plus a small Peel palette bridge. Floorp's default
``extensions.autoDisableScopes=15`` would disable a sideloaded unsigned add-on,
so the generator registers an already-seen, active entry in the profile's
``extensions.json`` and drops ``addonStartup.json.lz4`` so the next launch
loads the extension. The profile registry and startup cache are only updated
while Floorp is closed; ``prefs.js`` and ``user.js`` are never touched.
"""

from __future__ import annotations

import fcntl
import io
import json
import os
import time
import urllib.parse
import uuid
import zipfile
from functools import lru_cache
from pathlib import Path

EXTENSION_ID = "peel-page-theme@peel.local"
EXTENSION_NAME = "peel-page-theme@peel.local.xpi"
SOURCE_DIR = Path(__file__).resolve().parent.parent / "floorp-page-theme"
SOURCE_FILES = (
    "manifest.json",
    "peel-pages.js",
    "darkreader.js",
    "DARKREADER-LICENSE",
)
# The profile lock used by Gecko's nsProfileLock on Linux.
PROFILE_STARTUP_CACHE = "addonStartup.json.lz4"


def manifest() -> dict:
    return json.loads((SOURCE_DIR / "manifest.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def build_xpi() -> bytes:
    """Return a deterministic XPI containing the extension sources."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(
        buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for name in sorted(SOURCE_FILES):
            data = (SOURCE_DIR / name).read_bytes()
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return buffer.getvalue()


def extension_xpi_path(profile: Path) -> Path:
    return profile.resolve() / "extensions" / EXTENSION_NAME


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(content)
    os.replace(temporary, path)


def profile_in_use(profile: Path) -> bool:
    """Whether Floorp holds the Gecko profile lock for this profile."""
    lock = profile / ".parentlock"
    if not lock.exists():
        return False
    try:
        fd = os.open(lock, os.O_RDWR)
    except OSError:
        return False
    try:
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        else:
            fcntl.lockf(fd, fcntl.LOCK_UN)
            return False
    finally:
        os.close(fd)


def _root_uri(xpi: Path) -> str:
    quoted = urllib.parse.quote(str(xpi), safe="/:@")
    return f"jar:file://{quoted}!/"


def _permissions(config: dict) -> dict:
    api: list[str] = []
    origins: list[str] = []
    for item in config.get("permissions") or []:
        if item == "<all_urls>":
            origins.extend(["<all_urls>", "http://*/*", "https://*/*"])
        elif "://" in item:
            origins.append(item)
        elif isinstance(item, str):
            api.append(item)
    return {
        "permissions": api,
        "origins": origins,
        "data_collection": [],
    }


def _empty_permissions() -> dict:
    return {"permissions": [], "origins": [], "data_collection": []}


def _entry_template(config: dict, xpi: Path) -> dict:
    gecko = (config.get("browser_specific_settings") or {}).get("gecko") or {}
    sync_guid = uuid.uuid5(uuid.NAMESPACE_URL, f"peel:{EXTENSION_ID}")
    return {
        "id": EXTENSION_ID,
        "syncGUID": "{" + str(sync_guid) + "}",
        "version": config.get("version", "0"),
        "type": "extension",
        "loader": None,
        "updateURL": None,
        "installOrigins": None,
        "manifestVersion": int(config.get("manifest_version", 2)),
        "optionsURL": None,
        "optionsType": None,
        "optionsBrowserStyle": True,
        "aboutURL": None,
        "defaultLocale": {
            "name": config.get("name", "Peel Page Theme"),
            "description": config.get("description", ""),
            "creator": None,
            "developers": None,
            "translators": None,
            "contributors": None,
        },
        "visible": True,
        "active": True,
        "userDisabled": False,
        "appDisabled": False,
        "embedderDisabled": False,
        "installDate": 0,
        "updateDate": 0,
        "applyBackgroundUpdates": 1,
        "path": str(xpi),
        "skinnable": False,
        "sourceURI": None,
        "releaseNotesURI": None,
        "softDisabled": False,
        "foreignInstall": True,
        "strictCompatibility": True,
        "locales": [],
        "targetApplications": [
            {
                "id": "toolkit@mozilla.org",
                "minVersion": gecko.get("strict_min_version", "128.0"),
                "maxVersion": None,
            }
        ],
        "targetPlatforms": [],
        "signedState": 0,
        "signedTypes": [],
        "signedDate": None,
        "seen": True,
        "dependencies": [],
        "incognito": "spanning",
        "userPermissions": _permissions(config),
        "optionalPermissions": _empty_permissions(),
        "requestedPermissions": _empty_permissions(),
        "icons": {},
        "iconURL": None,
        "blocklistAttentionDismissed": False,
        "blocklistState": 0,
        "blocklistURL": None,
        "startupData": None,
        "hidden": False,
        "installTelemetryInfo": {
            "source": "app-profile",
            "method": "sideload",
        },
        "recommendationState": None,
        "rootURI": _root_uri(xpi),
        "location": "app-profile",
    }


def _desired_entry(existing: dict | None, config: dict, xpi: Path) -> dict:
    entry = (
        json.loads(json.dumps(existing))
        if existing is not None
        else _entry_template(config, xpi)
    )
    entry.update(
        {
            "id": EXTENSION_ID,
            "version": config.get("version", "0"),
            "type": "extension",
            "manifestVersion": int(config.get("manifest_version", 2)),
            "defaultLocale": {
                "name": config.get("name", "Peel Page Theme"),
                "description": config.get("description", ""),
                "creator": None,
                "developers": None,
                "translators": None,
                "contributors": None,
            },
            "visible": True,
            "active": True,
            "userDisabled": False,
            "appDisabled": False,
            "embedderDisabled": False,
            "softDisabled": False,
            "foreignInstall": True,
            "strictCompatibility": True,
            "signedState": 0,
            "signedTypes": [],
            "signedDate": None,
            "seen": True,
            "path": str(xpi),
            "rootURI": _root_uri(xpi),
            "location": "app-profile",
            "startupData": None,
            "hidden": False,
            "blocklistAttentionDismissed": False,
            "blocklistState": 0,
            "blocklistURL": None,
            "applyBackgroundUpdates": 1,
            "userPermissions": _permissions(config),
            "optionalPermissions": _empty_permissions(),
            "requestedPermissions": _empty_permissions(),
            "installTelemetryInfo": entry.get("installTelemetryInfo")
            or {"source": "app-profile", "method": "sideload"},
            "recommendationState": entry.get("recommendationState"),
        }
    )
    if "dependencies" not in entry:
        entry["dependencies"] = []
    if "locales" not in entry:
        entry["locales"] = []
    return entry


def _update_registry(profile: Path, xpi: Path, config: dict) -> bool:
    registry = profile / "extensions.json"
    if not registry.is_file():
        return False
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    addons = data.get("addons")
    if not isinstance(addons, list):
        return False

    index = next(
        (
            position
            for position, addon in enumerate(addons)
            if isinstance(addon, dict) and addon.get("id") == EXTENSION_ID
        ),
        None,
    )
    existing = addons[index] if index is not None else None
    desired = _desired_entry(existing, config, xpi)
    if desired == existing:
        return False

    now = int(time.time() * 1000)
    if existing is None:
        desired["installDate"] = now
        desired["updateDate"] = now
        addons.append(desired)
    else:
        desired["installDate"] = existing.get("installDate") or now
        desired["updateDate"] = now
        addons[index] = desired
    # Recount only the meaningful state; updateDate alone is not worth a write.
    if existing is not None:
        compare_existing = dict(existing)
        compare_desired = dict(desired)
        compare_existing["updateDate"] = compare_desired["updateDate"] = 0
        if compare_existing == compare_desired:
            return False
    _atomic_write_bytes(
        registry,
        json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
    )
    return True


def extension_ready(profile: Path | None) -> bool:
    if profile is None:
        return False
    xpi = extension_xpi_path(profile)
    try:
        if xpi.read_bytes() != build_xpi():
            return False
    except OSError:
        return False
    registry = profile / "extensions.json"
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    config = manifest()
    entry = next(
        (
            addon
            for addon in data.get("addons") or []
            if isinstance(addon, dict) and addon.get("id") == EXTENSION_ID
        ),
        None,
    )
    if entry is None:
        return False
    return (
        entry.get("active") is True
        and entry.get("userDisabled") is False
        and entry.get("appDisabled") is False
        and entry.get("softDisabled") is False
        and entry.get("version") == config.get("version", "0")
        and entry.get("path") == str(xpi)
        and entry.get("rootURI") == _root_uri(xpi)
        and entry.get("seen") is True
        and entry.get("foreignInstall") is True
    )


def extension_status(profile: Path | None) -> str:
    """Return ``ready``, ``busy``, ``pending`` or ``unavailable``."""
    if profile is None:
        return "unavailable"
    if extension_ready(profile):
        return "ready"
    if profile_in_use(profile):
        return "busy"
    return "pending"


def write_extension(profile: Path) -> tuple[list[Path], bool]:
    """Install/update the extension if its profile is closed.

    Returns the changed paths and whether the next launch needs a cache reset.
    """
    if profile_in_use(profile):
        return [], False
    if not (profile / "extensions.json").is_file():
        # A brand-new profile gets extensions.json on its first Floorp launch.
        return [], False
    config = manifest()
    xpi = extension_xpi_path(profile)
    xpi_bytes = build_xpi()
    changed: list[Path] = []
    try:
        current_xpi = xpi.read_bytes()
    except OSError:
        current_xpi = None
    xpi_changed = current_xpi != xpi_bytes
    if xpi_changed:
        _atomic_write_bytes(xpi, xpi_bytes)
        changed.append(xpi)
    registry_changed = _update_registry(profile, xpi, config)
    if registry_changed:
        changed.append(profile / "extensions.json")
    restart_required = xpi_changed or registry_changed
    if restart_required:
        cache = profile / PROFILE_STARTUP_CACHE
        try:
            cache.unlink()
        except FileNotFoundError:
            pass
    return changed, restart_required
