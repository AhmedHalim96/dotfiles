"""Application object, wallpaper sync worker and command-line entry point."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio  # noqa: E402

import gen_config as gen
import wallpaper as wp
from peelgen.settings_pages import parse_page_args, validate_page_target

from .common import APP_ID, DEFAULT_SETTINGS, register_app_icon
from .eww import (
    acquire_apply_lock,
    eww_binary,
    file_revision,
    release_apply_lock,
    restart_bar,
    stop_bar,
)
from .integrations import (
    apply_copyq_theme,
    apply_gtk,
    apply_neovim_theme,
    reload_dock,
    reload_mango,
    reload_swaync,
    validate_generated,
)
from .window import PeelSettingsWindow


class PeelSettingsApp(Adw.Application):
    def __init__(self, settings_path: Path):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.settings_path = settings_path
        self.window = None

    def _present_window(self):
        register_app_icon()
        if self.window is None:
            self.window = PeelSettingsWindow(self, self.settings_path)
        self.window.present()

    def do_activate(self):
        self._present_window()

    def do_command_line(self, command_line):
        args = list(command_line.get_arguments())[1:]
        page, subtab = parse_page_args(args)
        error = validate_page_target(page, subtab)
        if error:
            print(f"peel-settings: {error}", file=sys.stderr)
            command_line.set_exit_status(2)
            return 2
        self._present_window()
        if self.window is not None and page:
            if not self.window.open_page(page, subtab):
                print(
                    f"peel-settings: cannot open page {page!r}"
                    + (f" subtab {subtab!r}" if subtab else ""),
                    file=sys.stderr,
                )
                command_line.set_exit_status(2)
                return 2
        return 0


def wallpaper_signature(image: Path, scheme: str, mode: str, prefer: str) -> str:
    digest = hashlib.sha256()
    with image.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    digest.update(f"|{scheme}|{mode}|{prefer}".encode())
    return digest.hexdigest()


def wait_for_stable_wallpaper(
    timeout: float = 10.0, settle: float = 2.0
) -> Path | None:
    """Give Variety time to finish writing the metadata and the image."""
    deadline = time.monotonic() + timeout
    last: tuple | None = None
    stable_since = time.monotonic()
    while time.monotonic() < deadline:
        image = wp.read_variety_wallpaper()
        signature = None
        if image is not None:
            try:
                info = image.stat()
                marker = wp.VARIETY_WALLPAPER.stat()
                signature = (
                    str(image),
                    info.st_ino,
                    info.st_mtime_ns,
                    info.st_size,
                    marker.st_mtime_ns,
                )
            except OSError:
                signature = None
        now = time.monotonic()
        if signature is not None and signature == last:
            if now - stable_since >= settle:
                return image
        else:
            last = signature
            stable_since = now
        time.sleep(0.3)
    return wp.read_variety_wallpaper()


def sync_wallpaper(settings_path: Path) -> int:
    lock = acquire_apply_lock()
    if lock is None:
        print("another apply is still running", file=sys.stderr)
        return 1
    try:
        return _sync_wallpaper(settings_path)
    finally:
        release_apply_lock(lock)


def _sync_wallpaper(settings_path: Path) -> int:
    try:
        settings_before = settings_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"cannot read settings: {exc}", file=sys.stderr)
        return 1

    settings = gen.load_settings(settings_path)
    wallpaper = settings.get("wallpaper") or {}
    scheme = wallpaper.get("scheme", "scheme-tonal-spot")
    mode = wallpaper.get("mode", "dark")
    prefer = wallpaper.get("prefer", "saturation")

    image = wait_for_stable_wallpaper()
    if image is None:
        print("no Variety wallpaper found", file=sys.stderr)
        return 1

    signature = wallpaper_signature(image, scheme, mode, prefer)
    if wallpaper.get("last_hash") == signature:
        print(f"wallpaper unchanged ({image}); nothing to do")
        return 0

    try:
        palette = wp.matugen_palette(image, scheme, mode, prefer)
    except Exception as exc:  # noqa: BLE001 - command line reporting
        print(f"matugen failed: {exc}", file=sys.stderr)
        return 1

    updated = wp.apply_palette(settings, palette)
    updated.setdefault("wallpaper", {})["last_path"] = str(image)
    updated = gen.sanitize(updated)

    dirs = gen.TargetDirs()
    revision = int(time.time() * 1000)
    eww = eww_binary()
    if shutil.which(eww) is None:
        print("eww was not found on PATH", file=sys.stderr)
        return 1

    def rollback(detail: str) -> int:
        try:
            gen.atomic_write(settings_path, settings_before)
        except OSError as exc:
            print(f"rollback could not restore settings: {exc}", file=sys.stderr)
        try:
            gen.restore_backup(dirs)
        except Exception as exc:  # noqa: BLE001 - report rollback failure too
            print(f"rollback failed: {exc}", file=sys.stderr)
        try:
            restored = gen.load_settings(settings_path)
            restored_revision = file_revision(dirs.eww)
            if restored_revision is not None:
                restart_bar(eww, dirs, restored, restored_revision, preflight=False)
        except Exception as exc:  # noqa: BLE001 - report, do not hide the first error
            print(f"could not restart the old bar: {exc}", file=sys.stderr)
        print(detail, file=sys.stderr)
        return 1

    # The daemon hot-reloads config writes; take it down first so no reload
    # races the generated files.
    if not stop_bar(eww):
        print("could not stop the eww bar; palette unchanged", file=sys.stderr)
        return 1

    try:
        gen.atomic_write(settings_path, json.dumps(updated, indent=2) + "\n")
        gen.generate(updated, dirs, revision)

        validation = validate_generated(dirs, updated)
        if validation:
            return rollback("rejected: " + "; ".join(validation))

        applied, detail = restart_bar(eww, dirs, updated, revision)
        if not applied:
            return rollback(f"eww did not start with the new palette: {detail}")
    except Exception as exc:  # noqa: BLE001 - roll back and report anything
        return rollback(f"unexpected sync failure: {exc}")

    updated["wallpaper"]["last_hash"] = signature
    gen.atomic_write(
        settings_path, json.dumps(gen.sanitize(updated), indent=2) + "\n"
    )
    reload_mango()
    reload_swaync()
    if updated["dock"]["enabled"]:
        reload_dock()
    if updated["apps"]["gtk"]["enabled"]:
        apply_gtk(updated)

    if updated["apps"]["nvim"]["enabled"]:
        apply_neovim_theme(dirs)
    if updated["apps"]["copyq"]["enabled"]:
        status = apply_copyq_theme(dirs)
        if status == "saved":
            print(
                "CopyQ is not running; theme saved for next launch",
                file=sys.stderr,
            )
        elif status != "live":
            print("CopyQ theme could not be applied", file=sys.stderr)
    try:
        gen.commit_system_stage(dirs, revision)
    except Exception as exc:  # noqa: BLE001 - wallpaper sync still succeeded
        print(f"SDDM/Limine staging was skipped: {exc}", file=sys.stderr)
    floorp = updated["apps"]["floorp"]
    if floorp["enabled"] and floorp.get("pages", True):
        status = gen.floorp_extension_status(dirs.floorp)
        if status == "busy":
            print(
                "Floorp page theming is staged; close Floorp and apply again "
                "to activate the extension",
                file=sys.stderr,
            )
        elif status == "pending":
            print(
                "Floorp page theming needs one Floorp launch to initialize its "
                "profile, then apply again",
                file=sys.stderr,
            )
    print(f"wallpaper palette applied from {image}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Configure the Mango session")
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS)
    parser.add_argument(
        "--sync-wallpaper",
        action="store_true",
        help="derive the palette from the current Variety wallpaper and exit",
    )
    parser.add_argument(
        "--page",
        default=None,
        help="open a settings page directly (for example packages)",
    )
    parser.add_argument(
        "--subtab",
        default=None,
        help="open a subtab within --page (for example manage)",
    )
    args = parser.parse_args(argv)

    target_error = validate_page_target(args.page, args.subtab)
    if target_error:
        parser.error(target_error)

    settings_path = args.settings.expanduser()
    if args.sync_wallpaper:
        return sync_wallpaper(settings_path)

    app_args = [sys.argv[0]]
    if args.page:
        app_args.extend(["--page", args.page])
    if args.subtab:
        app_args.extend(["--subtab", args.subtab])
    app = PeelSettingsApp(settings_path)
    return app.run(app_args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
