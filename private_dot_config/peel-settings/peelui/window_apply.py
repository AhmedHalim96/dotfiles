"""Settings apply pipeline, generator invocation and live runtime reloads."""

from __future__ import annotations

import json
import shutil
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib  # noqa: E402

import gen_config as gen  # noqa: E402
import wallpaper as wp  # noqa: E402
from peelgen import bar_runtime, notify_runtime  # noqa: E402

from .common import GEN_SCRIPT, LAUNCHER, run  # noqa: E402
from .eww import (
    acquire_apply_lock,
    eww_binary,
    file_revision,
    ping_eww,
    release_apply_lock,
    restart_bar,
    stop_bar,
)
from .integrations import (
    apply_copyq_theme,
    apply_dock,
    apply_gtk,
    apply_gtklock,
    apply_neovim_theme,
    floorp_running,
    reload_dock,
    reload_mango,
    reload_swaync,
    restart_strata,
    system_sync_installed,
    validate_generated,
)


class _WindowApplyMixin:
    def apply_worker(self, data: dict, previous_text: str, dirty: dict):
        try:
            success, message = self._apply(data, previous_text, dirty)
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            success, message = False, f"Unexpected error: {exc}"
        GLib.idle_add(self.apply_done, success, message)

    def _restore(self, dirs: gen.TargetDirs, previous_text: str) -> None:
        gen.atomic_write(self.settings_path, previous_text)
        run(
            [
                sys.executable,
                str(GEN_SCRIPT),
                "--settings",
                str(self.settings_path),
                "--restore-backup",
            ]
        )

    def _apply(self, data: dict, previous_text: str, dirty: dict) -> tuple[bool, str]:
        lock = acquire_apply_lock()
        if lock is None:
            return False, "Another Peel apply or wallpaper sync is still running"
        try:
            return self._apply_locked(data, previous_text, dirty)
        finally:
            release_apply_lock(lock)

    def _bar_needs_restart(
        self, dirs: gen.TargetDirs, data: dict, target_runtime: str, eww: str
    ) -> bool:
        if bar_runtime.runtime_of(self.settings) != target_runtime:
            return True
        if bar_runtime.bar_render_changed(self.settings, data):
            return True
        if not bar_runtime.bar_render_files_current(
            dirs, self.settings, target_runtime
        ):
            return True
        if target_runtime == "gtk":
            return not bar_runtime.ready_marker_ok()
        # If eww is not running, let the apply bring the configured bar back.
        return not ping_eww(eww)

    def _apply_locked(
        self, data: dict, previous_text: str, dirty: dict
    ) -> tuple[bool, str]:
        dirs = gen.TargetDirs()
        settings_text = json.dumps(data, indent=2) + "\n"
        previous_runtime = bar_runtime.runtime_of(self.settings)
        target_runtime = bar_runtime.runtime_of(data)
        previous_backend = notify_runtime.backend_of(self.settings)
        target_backend = notify_runtime.backend_of(data)
        notifications_switched = False
        eww = eww_binary()
        eww_available = shutil.which(eww) is not None
        if target_runtime == "eww" and not eww_available:
            return False, "eww was not found on PATH"
        bar_restart = self._bar_needs_restart(dirs, data, target_runtime, eww)

        # When the bar is being restarted, stop it before any generated file
        # changes: eww hot-reloads on write, and the GTK bar is restarted
        # explicitly after validation so a partial config is never rendered.
        if bar_restart:
            if previous_runtime == "gtk":
                stopped, detail = bar_runtime.stop_gtk_bar(dirs)
            elif eww_available:
                stopped = stop_bar(eww)
                detail = "" if stopped else "eww did not stop"
            else:
                stopped, detail = True, ""
            if not stopped:
                return False, (
                    f"Could not stop the {previous_runtime} bar; nothing was changed"
                    + (f": {detail}" if detail else "")
                )

        def recover_old_bar() -> None:
            if not bar_restart:
                return
            if previous_runtime == "gtk":
                bar_runtime.start_gtk_bar(dirs)
            elif eww_available:
                restored_revision = file_revision(dirs.eww)
                if restored_revision is not None:
                    restart_bar(
                        eww, dirs, self.settings, restored_revision, preflight=False
                    )

        def fail_apply(message: str) -> tuple[bool, str]:
            if (
                bar_restart
                and target_runtime == "gtk"
                and previous_runtime != "gtk"
            ):
                # A failed first GTK start may have left the unit enabled.
                bar_runtime.leave_gtk(dirs)
            try:
                self._restore(dirs, previous_text)
            except Exception as exc:  # noqa: BLE001 - always try to revive the bar
                message += f" (restore failed: {exc})"
            if notifications_switched:
                try:
                    notify_runtime.switch_backend(dirs, previous_backend)
                except Exception:
                    pass
            recover_old_bar()
            try:
                notify_runtime.sync_overlay(
                    dirs, previous_runtime, previous_backend
                )
            except Exception:
                pass
            return False, message

        try:
            gen.atomic_write(self.settings_path, settings_text)
            revision = int(time.time() * 1000)
            generator_args = [
                sys.executable,
                str(GEN_SCRIPT),
                "--settings",
                str(self.settings_path),
                "--revision",
                str(revision),
                "--no-system-commit",
            ]
            if not bar_restart:
                generator_args.append("--preserve-bar-revision")
            generated = run(generator_args, timeout=120)
        except Exception as exc:  # noqa: BLE001 - restore the old bar below
            return fail_apply(f"Generator failed: {exc}")
        if generated.returncode != 0:
            return fail_apply(
                f"Generator failed: {generated.stderr.strip() or generated.stdout.strip()}"
            )

        try:
            validation = validate_generated(dirs, data)
        except Exception as exc:  # noqa: BLE001 - restore the old bar below
            return fail_apply(f"Validation failed: {exc}")
        if validation:
            return fail_apply("Rejected: " + "; ".join(validation))

        summary: list[str] = []

        if bar_restart:
            if target_runtime == "gtk":
                applied, detail = bar_runtime.start_gtk_bar(dirs)
                if not applied:
                    return fail_apply("GTK bar did not start: " + detail)
                if previous_runtime == "eww":
                    disabled, detail = bar_runtime.disable_unit(
                        dirs, bar_runtime.EWW_UNIT
                    )
                    if not disabled:
                        return fail_apply(
                            "Could not disable eww-bar.service: " + detail
                        )
                summary.append("Bar (GTK)")
            else:
                if previous_runtime == "gtk":
                    # Stop/disable the GTK backend before eww takes back the bar.
                    left, detail = bar_runtime.leave_gtk(dirs)
                    if not left:
                        return fail_apply(
                            "Could not disable peel-bar.service: " + detail
                        )
                    enabled, detail = bar_runtime.enable_unit(
                        dirs, bar_runtime.EWW_UNIT
                    )
                    if not enabled:
                        return fail_apply(
                            "Could not enable eww-bar.service: " + detail
                        )
                applied, detail = restart_bar(eww, dirs, data, revision)
                if not applied:
                    return fail_apply(
                        "eww did not start with the new config: " + detail
                    )
                summary.append("Bar")

        if target_backend != previous_backend:
            notifications_switched = True
            switched, detail = notify_runtime.switch_backend(dirs, target_backend)
            if not switched:
                return fail_apply("Notification backend did not switch: " + detail)
            summary.append(
                "Notifications (SwayNC)"
                if target_backend == "swaync"
                else "Notifications (Peel GTK)"
            )
        swaync_started = notifications_switched and target_backend == "swaync"

        overlay_ok, overlay_detail = notify_runtime.sync_overlay(
            dirs, target_runtime, target_backend
        )
        if not overlay_ok:
            return fail_apply(
                "Notification overlay did not update: " + overlay_detail
            )

        dock_theme_changed = any(dirty[key] for key in ("colors", "wallpaper"))
        if dirty["dock"]:
            if data["dock"]["enabled"]:
                status = apply_dock(dirs, True)
                summary.append("Dock" if status == "live" else "Dock (saved)")
            else:
                status = apply_dock(dirs, False)
                summary.append("Dock (disabled)" if status == "removed" else "Dock (saved)")
        elif data["dock"]["enabled"] and dock_theme_changed:
            summary.append("Dock" if reload_dock() else "Dock (saved)")

        if any(
            dirty[key] for key in ("mango", "displays", "colors", "wallpaper")
        ):
            reloaded = reload_mango()
            if dirty["displays"]:
                summary.append("Displays" if reloaded else "Displays (saved)")
            if any(dirty[key] for key in ("mango", "colors", "wallpaper")):
                summary.append("Mango" if reloaded else "Mango (saved)")

        if any(dirty[key] for key in ("colors", "apps", "wallpaper")):
            summary.append("kitty")
            summary.append("fuzzel")

        if dirty["launcher"]:
            summary.append("Launcher")

        if dirty["apps"] and data["apps"]["yazi"]["enabled"]:
            summary.append("Yazi (next launch)")

        if any(dirty[key] for key in ("colors", "apps", "wallpaper")) and data["apps"][
            "nvim"
        ]["enabled"]:
            status = apply_neovim_theme(dirs)
            summary.append("Neovim" if status == "live" else "Neovim (next launch)")
        elif (
            dirty["apps"]
            and self.settings["apps"]["nvim"]["enabled"]
            and not data["apps"]["nvim"]["enabled"]
        ):
            summary.append("Neovim (theme removed)")

        if dirty["apps"] and data["apps"]["zed"]["enabled"]:
            summary.append(
                f"Zed (theme ready; pick {gen.zed_theme_name(data)} in Zed)"
            )
        elif dirty["apps"] and self.settings["apps"]["zed"]["enabled"]:
            summary.append("Zed (theme removed)")

        if any(dirty[key] for key in ("colors", "apps")) and data["apps"][
            "starship"
        ]["enabled"]:
            summary.append("Starship prompt (next prompt)")
        elif dirty["apps"] and self.settings["apps"]["starship"]["enabled"]:
            summary.append("Starship prompt (removed)")

        if any(dirty[key] for key in ("colors", "apps", "wallpaper")) and data["apps"][
            "copyq"
        ]["enabled"]:
            status = apply_copyq_theme(dirs)
            if status == "live":
                summary.append("CopyQ")
            elif status == "saved":
                summary.append("CopyQ (next launch)")

        if (
            dirty["apps"]
            and data["apps"]["swaync"]["enabled"]
            and not swaync_started
        ):
            if reload_swaync():
                summary.append("SwayNC")
            else:
                summary.append("SwayNC (next launch)")
        elif (
            dirty["apps"]
            and self.settings["apps"]["swaync"]["enabled"]
            and not swaync_started
        ):
            reload_swaync()
            summary.append("SwayNC (restored)")

        if dirty["apps"] and data["apps"]["strata"]["enabled"]:
            if restart_strata():
                summary.append("Strata")
            else:
                summary.append("Strata (next launch)")

        if dirty["apps"] and data["apps"]["floorp"]["enabled"]:
            floorp_settings = data["apps"]["floorp"]
            pages_status = (
                gen.floorp_extension_status(dirs.floorp)
                if floorp_settings.get("pages", True)
                else "ready"
            )
            if pages_status == "busy":
                summary.append("Floorp (close Floorp and Apply again for page theming)")
            elif pages_status == "pending":
                summary.append("Floorp pages (launch Floorp once, then Apply again)")
            else:
                summary.append(
                    "Floorp (next launch)" if floorp_running() else "Floorp"
                )

        if any(dirty[key] for key in ("apps", "colors")) and data["apps"]["gtk"][
            "enabled"
        ]:
            apply_gtk(data)
            summary.append("GTK (next launch)")

        if any(dirty[key] for key in ("apps", "colors", "wallpaper")):
            if data["apps"].get("kvantum", {}).get("enabled", True):
                summary.append("Qt (next launch)")
            elif self.settings["apps"].get("kvantum", {}).get("enabled", True):
                summary.append("Qt (theme removed)")

        if dirty["apps"] and data["apps"]["gtklock"]["enabled"]:
            status = apply_gtklock(dirs, True)
            summary.append("Lock screen" if status == "live" else "Lock screen (next login)")
        elif dirty["apps"] and self.settings["apps"]["gtklock"]["enabled"]:
            apply_gtklock(dirs, False)
            summary.append("Lock screen (removed)")

        sddm_changed = dirty["apps"] and (
            data["apps"]["sddm"] != self.settings["apps"]["sddm"]
        )
        limine_changed = dirty["apps"] and (
            data["apps"]["limine"] != self.settings["apps"]["limine"]
        )
        system_dirty = (
            any(dirty[key] for key in ("colors", "wallpaper"))
            or sddm_changed
            or limine_changed
        )
        if system_dirty:
            installed = system_sync_installed()
            if data["apps"]["sddm"]["enabled"]:
                summary.append(
                    "SDDM (next logout)" if installed else "SDDM (root setup pending)"
                )
            elif sddm_changed:
                summary.append("SDDM (restored)")
            if data["apps"]["limine"]["enabled"]:
                summary.append(
                    "Limine (next reboot)" if installed else "Limine (root setup pending)"
                )
            elif limine_changed:
                summary.append("Limine (restored)")

        if dirty["wallpaper"]:
            if data["wallpaper"]["auto_sync"]:
                wp.install_units(LAUNCHER)
            else:
                wp.remove_units()

        if dirty["commands"]:
            summary.append("Peel commands")

        if dirty["droidcam"]:
            summary.append("DroidCam")

        if not summary:
            summary.append("settings")
        # The generator rewrites the staged manifest on every run, so commit
        # the marker on every successful apply to keep ready and manifest in
        # sync. The root helper is idempotent.
        try:
            gen.commit_system_stage(dirs, revision)
        except Exception as exc:  # noqa: BLE001 - staged output is optional
            summary.append(f"SDDM/Limine pending ({exc})")
        return True, "Applied: " + ", ".join(summary)

    def apply_done(self, success: bool, message: str):
        self.apply_button.set_sensitive(True)
        self.apply_button.set_label("Apply")
        if success:
            self.saved_text = json.dumps(self.settings, indent=2) + "\n"
            self.settings = gen.load_settings(self.settings_path)
            self.saved_text = json.dumps(self.settings, indent=2) + "\n"
            self.populate(self.settings)
            if hasattr(self, "refresh_system_checks"):
                self.refresh_system_checks()
        else:
            self.apply_button.add_css_class("suggested-action")
        self.toast(message)
        return False
