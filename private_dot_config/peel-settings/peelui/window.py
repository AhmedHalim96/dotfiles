"""The Peel Settings window and its apply pipeline."""

from __future__ import annotations

import copy
import json
import shutil
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

import gen_config as gen
import wallpaper as wp
from peelgen import bar_runtime

from .common import (
    APP_ICON_NAME,
    DIRTY_SECTIONS,
    GEN_SCRIPT,
    LAUNCHER,
    PRESETS_DIR,
    run,
)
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
from .pages import (
    AppsPageMixin,
    BarPageMixin,
    CommandsPageMixin,
    DockPageMixin,
    MangoPageMixin,
    SystemPageMixin,
    WallpaperPageMixin,
)
from .widgets import ColorRow, NumberRow, TextRow


class PeelSettingsWindow(
    BarPageMixin,
    MangoPageMixin,
    AppsPageMixin,
    CommandsPageMixin,
    DockPageMixin,
    WallpaperPageMixin,
    SystemPageMixin,
    Adw.ApplicationWindow,
):
    def __init__(self, app: Gtk.Application, settings_path: Path):
        super().__init__(application=app, title="Peel Settings")
        self.set_icon_name(APP_ICON_NAME)
        self.set_default_size(1040, 840)
        self.settings_path = settings_path
        self.presets = self.load_presets()
        self.dirty = {key: False for key in DIRTY_SECTIONS}
        self.color_rows: dict[str, ColorRow] = {}
        self.number_rows: dict[str, NumberRow] = {}
        self.layouts: list[dict[str, list[str]]] = []
        self.layout_monitor_index = 0
        self.layout_columns: dict[str, Gtk.ListBox] = {}
        self.layout_empty_labels: dict[str, Gtk.Label] = {}
        self._layout_guard = False
        self._layout_render_pending = False
        self.mango_color_rows: dict[str, ColorRow] = {}
        self.mango_number_rows: dict[str, NumberRow] = {}
        self.mango_switch_rows: dict[str, Adw.SwitchRow] = {}
        self.kitty_number_rows: dict[str, NumberRow] = {}
        self.kitty_text_rows: dict[str, TextRow] = {}
        self.fuzzel_number_rows: dict[str, NumberRow] = {}
        self.fuzzel_text_rows: dict[str, TextRow] = {}
        self.settings = gen.load_settings(self.settings_path)
        self.saved_text = json.dumps(self.settings, indent=2) + "\n"
        self.wallpaper_path = wp.read_variety_wallpaper()

        self.connect("close-request", self._on_close_request)
        self._install_app_css()
        self.build_ui()
        self.populate(self.settings)

    def _on_close_request(self, *_args):
        self._shutdown_commands()
        return False

    # ---- data ---------------------------------------------------------
    @staticmethod
    def load_presets() -> list[dict]:
        presets = []
        if PRESETS_DIR.exists():
            for path in sorted(PRESETS_DIR.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(data.get("colors"), dict):
                    presets.append(data)
        return presets

    def mark_dirty(self, section: str):
        self.dirty[section] = True
        self.apply_button.add_css_class("suggested-action")

    # ---- UI -----------------------------------------------------------
    def _install_app_css(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(
            b"""
.peel-layout-list {
  padding: 4px;
}
.peel-layout-list.peel-layout-drop {
  box-shadow: inset 0 0 0 2px alpha(@accent_bg_color, 0.85);
}
"""
        )
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def build_ui(self):
        self.stack = Adw.ViewStack()
        pages = (
            ("bar", "Bar", "view-grid-symbolic", self.build_bar_page),
            (
                "mango",
                "Mango",
                "preferences-desktop-appearance-symbolic",
                self.build_mango_page,
            ),
            (
                "apps",
                "Apps",
                "preferences-desktop-apps-symbolic",
                self.build_apps_page,
            ),
            (
                "commands",
                "Commands",
                "utilities-terminal-symbolic",
                self.build_commands_page,
            ),
            ("dock", "Dock", "view-bottom-pane-symbolic", self.build_dock_page),
            (
                "wallpaper",
                "Wallpaper",
                "preferences-desktop-wallpaper-symbolic",
                self.build_wallpaper_page,
            ),
            (
                "system",
                "System",
                "view-list-symbolic",
                self.build_system_page,
            ),
        )
        self._page_titles = {name: title for name, title, _, _ in pages}
        for name, title, icon_name, builder in pages:
            self.stack.add_titled_with_icon(builder(), name, title, icon_name)

        self.sidebar = Adw.ViewSwitcherSidebar()
        self.sidebar.set_stack(self.stack)
        self.sidebar.connect("activated", self._on_sidebar_activated)
        sidebar_header = Adw.HeaderBar()
        sidebar_header.set_title_widget(Adw.WindowTitle(title="Peel Settings"))
        sidebar_toolbar = Adw.ToolbarView()
        sidebar_toolbar.add_top_bar(sidebar_header)
        sidebar_toolbar.set_content(self.sidebar)
        sidebar_page = Adw.NavigationPage(
            title="Peel Settings",
            tag="sidebar",
            child=sidebar_toolbar,
        )

        content_header = Adw.HeaderBar()
        self.page_title = Adw.WindowTitle(title="Bar")
        content_header.set_title_widget(self.page_title)

        self.apply_button = Gtk.Button(label="Apply")
        self.apply_button.add_css_class("suggested-action")
        self.apply_button.connect("clicked", self.on_apply)
        content_header.pack_end(self.apply_button)

        self.reset_button = Gtk.Button(label="Reset")
        self.reset_button.connect("clicked", self.on_reset)
        content_header.pack_start(self.reset_button)

        content_toolbar = Adw.ToolbarView()
        content_toolbar.add_top_bar(content_header)
        content_toolbar.set_content(self.stack)
        self.content_page = Adw.NavigationPage(
            title="Bar",
            tag="content",
            child=content_toolbar,
        )

        self.split_view = Adw.NavigationSplitView()
        self.split_view.set_min_sidebar_width(210)
        self.split_view.set_max_sidebar_width(260)
        self.split_view.set_sidebar_width_fraction(0.24)
        self.split_view.set_sidebar(sidebar_page)
        self.split_view.set_content(self.content_page)

        self.stack.connect("notify::visible-child", self._on_visible_page_changed)
        self._update_page_title()

        breakpoint = Adw.Breakpoint.new(
            Adw.BreakpointCondition.parse("max-width: 700sp")
        )
        breakpoint.add_setter(self.split_view, "collapsed", True)
        breakpoint.add_setter(self.sidebar, "mode", Adw.SidebarMode.PAGE)
        self.add_breakpoint(breakpoint)

        self.toast_overlay = Adw.ToastOverlay()
        self.toast_overlay.set_child(self.split_view)
        self.set_content(self.toast_overlay)

    def _on_sidebar_activated(self, *_args):
        if self.split_view.get_collapsed():
            self.split_view.set_show_content(True)

    def _on_visible_page_changed(self, *_args):
        self._update_page_title()

    def _update_page_title(self):
        name = self.stack.get_visible_child_name()
        title = self._page_titles.get(name, "Peel Settings")
        self.page_title.set_title(title)
        self.content_page.set_title(title)
        settings_page = name != "system"
        self.apply_button.set_visible(settings_page)
        self.reset_button.set_visible(settings_page)

    def make_page(self, groups) -> Gtk.ScrolledWindow:
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        body.set_margin_top(18)
        body.set_margin_bottom(24)
        body.set_margin_start(18)
        body.set_margin_end(18)
        for group in groups:
            body.append(group)

        clamp = Adw.Clamp(maximum_size=760, tightening_threshold=620)
        clamp.set_child(body)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_child(clamp)
        return scrolled


    def populate(self, settings: dict):
        self.settings = settings
        self.populate_bar(settings)
        self.populate_mango(settings)
        self.populate_apps(settings)
        self.populate_commands(settings)
        self.populate_dock(settings)
        self.populate_wallpaper(settings)

        if getattr(self, "preset_dropdown", None):
            self.preset_dropdown.set_selected(0)
        self.dirty = {key: False for key in self.dirty}
        self.apply_button.remove_css_class("suggested-action")

    def on_preset(self, dropdown, _param):
        index = dropdown.get_selected()
        if index <= 0 or index > len(self.presets):
            return
        preset = self.presets[index - 1]
        colors = preset.get("colors", {})
        for key, row in self.color_rows.items():
            if key in colors:
                row.set_hex(colors[key])
        for key, row in self.mango_color_rows.items():
            role = wp.MANGO_FROM_PALETTE.get(key)
            if role and role in colors:
                row.set_hex(colors[role])
        self.mark_dirty("colors")
        self.mark_dirty("mango")
        dropdown.set_selected(0)
        name = preset.get("name", "preset")
        self.toast(f"Applying {name}…")
        self.on_apply(None)

    def on_reset(self):
        self.settings = gen.load_settings(self.settings_path)
        self.saved_text = json.dumps(self.settings, indent=2) + "\n"
        self.populate(self.settings)
        self.toast("Reverted to the saved settings")


    def collect(self) -> dict:
        data = copy.deepcopy(self.settings)
        self.collect_bar(data)
        self.collect_mango(data)
        self.collect_apps(data)
        self.collect_commands(data)
        self.collect_dock(data)
        self.collect_wallpaper(data)
        return gen.sanitize(data)

    def toast(self, message: str):
        toast = Adw.Toast(title=message, timeout=5)
        self.toast_overlay.add_toast(toast)

    def on_apply(self, _button):
        if not self.apply_button.get_sensitive():
            return
        if not any(self.dirty.values()):
            self.toast("Nothing to apply")
            return
        data = self.collect()
        previous_text = self.saved_text
        dirty = dict(self.dirty)
        self.apply_button.set_sensitive(False)
        self.apply_button.set_label("Applying…")
        threading.Thread(
            target=self.apply_worker,
            args=(data, previous_text, dirty),
            daemon=True,
        ).start()

    # ---- wallpaper events ---------------------------------------------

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

    def _apply_locked(
        self, data: dict, previous_text: str, dirty: dict
    ) -> tuple[bool, str]:
        dirs = gen.TargetDirs()
        settings_text = json.dumps(data, indent=2) + "\n"
        previous_runtime = bar_runtime.runtime_of(self.settings)
        target_runtime = bar_runtime.runtime_of(data)
        eww = eww_binary()
        eww_available = shutil.which(eww) is not None
        if target_runtime == "eww" and not eww_available:
            return False, "eww was not found on PATH"

        # Both backends must be stopped before any generated file changes:
        # eww hot-reloads on write, and the GTK bar is restarted explicitly
        # after validation so a partially written config is never rendered.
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
            if previous_runtime == "gtk":
                bar_runtime.start_gtk_bar(dirs)
            elif eww_available:
                restored_revision = file_revision(dirs.eww)
                if restored_revision is not None:
                    restart_bar(
                        eww, dirs, self.settings, restored_revision, preflight=False
                    )

        def fail_apply(message: str) -> tuple[bool, str]:
            if target_runtime == "gtk" and previous_runtime != "gtk":
                # A failed first GTK start may have left the unit enabled.
                bar_runtime.leave_gtk(dirs)
            try:
                self._restore(dirs, previous_text)
            except Exception as exc:  # noqa: BLE001 - always try to revive the bar
                message += f" (restore failed: {exc})"
            recover_old_bar()
            return False, message

        try:
            gen.atomic_write(self.settings_path, settings_text)
            revision = int(time.time() * 1000)
            generated = run(
                [
                    sys.executable,
                    str(GEN_SCRIPT),
                    "--settings",
                    str(self.settings_path),
                    "--revision",
                    str(revision),
                    "--no-system-commit",
                ],
                timeout=120,
            )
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
                    return fail_apply("Could not disable peel-bar.service: " + detail)
                enabled, detail = bar_runtime.enable_unit(
                    dirs, bar_runtime.EWW_UNIT
                )
                if not enabled:
                    return fail_apply("Could not enable eww-bar.service: " + detail)
            applied, detail = restart_bar(eww, dirs, data, revision)
            if not applied:
                return fail_apply("eww did not start with the new config: " + detail)
            summary.append("Bar")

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

        if any(dirty[key] for key in ("mango", "colors", "wallpaper")):
            if reload_mango():
                summary.append("Mango")
            else:
                summary.append("Mango (saved)")

        if any(dirty[key] for key in ("colors", "apps", "wallpaper")):
            summary.append("kitty")
            summary.append("fuzzel")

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

        if any(dirty[key] for key in ("colors", "apps", "wallpaper")) and data["apps"][
            "copyq"
        ]["enabled"]:
            status = apply_copyq_theme(dirs)
            if status == "live":
                summary.append("CopyQ")
            elif status == "saved":
                summary.append("CopyQ (next launch)")

        if dirty["apps"] and data["apps"]["swaync"]["enabled"]:
            if reload_swaync():
                summary.append("SwayNC")
            else:
                summary.append("SwayNC (next launch)")
        elif dirty["apps"] and self.settings["apps"]["swaync"]["enabled"]:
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
