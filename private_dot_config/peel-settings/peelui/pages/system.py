"""System page: health checks, lock screen, login screen and boot menu."""

from __future__ import annotations

import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from peelgen import health  # noqa: E402

from ..integrations import system_sync_installed, system_sync_status


_STATUS_ICONS = {
    "ok": "emblem-ok-symbolic",
    "warn": "dialog-warning-symbolic",
    "error": "dialog-error-symbolic",
    "unknown": "help-about-symbolic",
}
_STATUS_CSS = {
    "ok": "success",
    "warn": "warning",
    "error": "error",
    "unknown": "dim-label",
}


class SystemPageMixin:
    def build_system_page(self):
        self._system_check_seq = 0
        self._system_checking = False
        self._system_fix_running = False
        self._system_results: list[health.CheckResult] = []
        self._system_timestamp = ""
        self.system_groups_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=18
        )
        page = self.make_tabbed_page(
            "system",
            [
                (
                    "status",
                    "Status",
                    [self.build_system_banner_group(), self.system_groups_box],
                ),
                ("lock", "Lock screen", [self.build_gtklock_group()]),
                ("login", "Login screen", [self.build_sddm_group()]),
                ("boot", "Boot menu", [self.build_limine_group()]),
            ],
        )
        GLib.idle_add(self._start_initial_system_check)
        return page

    def build_gtklock_group(self):
        group = Adw.PreferencesGroup(
            title="gtklock",
            description=(
                "Lock screen colours and the current wallpaper. "
                "SUPER+ALT+L locks directly; the logind bridge makes the "
                "Eww lock button and loginctl lock-session work too."
            ),
        )
        self.gtklock_switch = Adw.SwitchRow(
            title="Use Peel lock screen",
            subtitle="Writes config.ini, style.css and the peel-lock user service",
        )
        self.gtklock_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.gtklock_switch)

        keybind = Adw.ActionRow(
            title="Keyboard shortcut",
            subtitle="SUPER+ALT+L is generated into the Mango fragment",
        )
        group.add(keybind)

        bridge = Adw.ActionRow(
            title="Logind bridge",
            subtitle="~/.config/systemd/user/peel-lock.service",
        )
        group.add(bridge)
        return group

    def build_sddm_group(self):
        group = Adw.PreferencesGroup(
            title="SDDM",
            description=(
                "A Peel copy of the Astronaut greeter. It is staged for the "
                "root sync helper and applied at the next logout or reboot; "
                "the active session and SDDM are never restarted."
            ),
        )
        self.sddm_switch = Adw.SwitchRow(
            title="Use Peel Astronaut theme",
            subtitle="Palette and wallpaper in /usr/share/sddm/themes/peel-astronaut",
        )
        self.sddm_switch.connect("notify::active", lambda *_: self.mark_dirty("apps"))
        group.add(self.sddm_switch)

        row = Adw.ActionRow(title="Theme sync")
        self.sddm_status_label = Gtk.Label(label="", xalign=1)
        self.sddm_status_label.add_css_class("dim-label")
        row.add_suffix(self.sddm_status_label)
        group.add(row)
        return group

    def build_limine_group(self):
        group = Adw.PreferencesGroup(
            title="Limine",
            description=(
                "Boot menu colours and wallpaper. The root sync helper "
                "updates /boot/EFI/limine without touching boot entries; "
                "changes appear at the next reboot."
            ),
        )
        self.limine_switch = Adw.SwitchRow(
            title="Match Limine to the palette",
            subtitle="Copies a 1920x1080 wallpaper and updates only palette keys",
        )
        self.limine_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.limine_switch)

        row = Adw.ActionRow(title="Boot menu sync")
        self.limine_status_label = Gtk.Label(label="", xalign=1)
        self.limine_status_label.add_css_class("dim-label")
        row.add_suffix(self.limine_status_label)
        group.add(row)
        return group

    # ---- Populate / Collect -----------------------------------------

    def populate_system(self, settings: dict):
        gtklock = settings["apps"]["gtklock"]
        self.gtklock_switch.set_active(bool(gtklock.get("enabled", True)))
        sddm = settings["apps"]["sddm"]
        self.sddm_switch.set_active(bool(sddm.get("enabled", True)))
        limine = settings["apps"]["limine"]
        self.limine_switch.set_active(bool(limine.get("enabled", True)))

        installed = system_sync_installed()
        status = system_sync_status()
        revision = status.get("revision")
        failed = bool(status.get("errors"))
        if installed:
            detail = f"root helper ready · rev {revision}" if revision else "root helper ready"
            if failed:
                detail += " · last run failed"
        else:
            detail = "one-time sudo setup required"
        for label in (self.sddm_status_label, self.limine_status_label):
            label.set_text(detail)
            label.set_tooltip_text(
                "See the system sync instructions in README.md"
                if not installed
                else "Last applied revision: " + str(revision or "unknown")
            )

    def collect_system(self, data: dict):
        apps = dict(data.get("apps") or {})
        apps["gtklock"] = {"enabled": self.gtklock_switch.get_active()}
        apps["sddm"] = {"enabled": self.sddm_switch.get_active()}
        apps["limine"] = {"enabled": self.limine_switch.get_active()}
        data["apps"] = apps

    def build_system_banner_group(self):
        group = Adw.PreferencesGroup()
        self.system_summary_row = Adw.ActionRow(
            title="System status",
            subtitle="Not checked yet",
        )
        self.system_status_icon = Gtk.Image.new_from_icon_name(
            "emblem-system-symbolic"
        )
        self.system_status_icon.set_valign(Gtk.Align.CENTER)
        self.system_status_icon.add_css_class("dim-label")
        self.system_summary_row.add_prefix(self.system_status_icon)

        self.system_recheck_button = Gtk.Button(label="Recheck")
        self.system_recheck_button.set_valign(Gtk.Align.CENTER)
        self.system_recheck_button.connect(
            "clicked", lambda *_: self.refresh_system_checks()
        )
        self.system_summary_row.add_suffix(self.system_recheck_button)
        group.add(self.system_summary_row)
        return group

    def _start_initial_system_check(self):
        self.refresh_system_checks()
        return False

    # ---- Worker / rendering -------------------------------------------

    def refresh_system_checks(self):
        if not hasattr(self, "system_summary_row"):
            return
        self._system_check_seq += 1
        sequence = self._system_check_seq
        self._system_checking = True
        self.system_recheck_button.set_sensitive(False)
        self.system_recheck_button.set_label("Checking…")
        self.system_summary_row.set_title("Checking system…")
        self.system_summary_row.set_subtitle("Running read-only health checks")
        self._set_system_icon("unknown", "view-refresh-symbolic")
        threading.Thread(
            target=self._system_checks_worker,
            args=(sequence,),
            daemon=True,
        ).start()

    def _system_checks_worker(self, sequence: int):
        results: list[health.CheckResult] = []
        error = ""
        try:
            results = health.run_checks(settings_path=self.settings_path)
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            error = str(exc)
        GLib.idle_add(self._system_checks_done, sequence, results, error)

    def _system_checks_done(self, sequence: int, results, error: str):
        if sequence != self._system_check_seq:
            return False
        self._system_checking = False
        self.system_recheck_button.set_sensitive(True)
        self.system_recheck_button.set_label("Recheck")
        if error:
            self._system_results = []
            self._render_system_error(error)
            return False
        self._system_results = list(results)
        self._system_timestamp = time.strftime("%H:%M:%S")
        self._render_system_results(self._system_results)
        return False

    def _render_system_error(self, error: str):
        self.system_summary_row.set_title("Checks failed")
        self.system_summary_row.set_subtitle(error)
        self._set_system_icon("error")
        self._clear_system_groups()
        group = Adw.PreferencesGroup(title="Health checks")
        row = Adw.ActionRow(title="Could not run health checks", subtitle=error)
        group.add(row)
        self.system_groups_box.append(group)

    def _clear_system_groups(self):
        child = self.system_groups_box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self.system_groups_box.remove(child)
            child = next_child

    def _set_system_icon(self, status: str, icon_name: str | None = None):
        for css in set(_STATUS_CSS.values()):
            self.system_status_icon.remove_css_class(css)
        icon = icon_name or _STATUS_ICONS.get(status, "dialog-information-symbolic")
        self.system_status_icon.set_from_icon_name(icon)
        self.system_status_icon.add_css_class(
            _STATUS_CSS.get(status, "dim-label")
        )

    def _render_system_results(self, results: list[health.CheckResult]):
        summary = health.summarize(results)
        overall = health.overall_status(results)
        titles = {
            "ok": "Healthy",
            "warn": "Warnings",
            "error": "Issues found",
        }
        self.system_summary_row.set_title(titles.get(overall, "System status"))
        checked = f"checked {self._system_timestamp}" if self._system_timestamp else ""
        if overall == "ok":
            subtitle = (
                f"{summary['ok']} check"
                f"{'s' if summary['ok'] != 1 else ''} passed"
            )
        else:
            subtitle = (
                f"{summary['error']} issue"
                f"{'s' if summary['error'] != 1 else ''}, "
                f"{summary['warn']} warning"
                f"{'s' if summary['warn'] != 1 else ''}, "
                f"{summary['ok']} ok"
            )
        if summary.get("unknown"):
            subtitle += f", {summary['unknown']} unknown"
        if checked:
            subtitle += f" · {checked}"
        self.system_summary_row.set_subtitle(subtitle)
        self._set_system_icon(overall)

        self._clear_system_groups()
        by_category: dict[str, list[health.CheckResult]] = {}
        for check in results:
            by_category.setdefault(check.category, []).append(check)
        for category in health.CATEGORY_ORDER:
            items = by_category.get(category)
            if not items:
                continue
            group = Adw.PreferencesGroup(
                title=health.CATEGORY_TITLES.get(category, category)
            )
            for check in items:
                group.add(self._build_system_check_row(check))
            self.system_groups_box.append(group)

    def _build_system_check_row(self, check: health.CheckResult):
        row = Adw.ExpanderRow(title=check.title, subtitle=check.summary)
        icon = Gtk.Image.new_from_icon_name(
            _STATUS_ICONS.get(check.status, "dialog-information-symbolic")
        )
        icon.set_valign(Gtk.Align.CENTER)
        icon.add_css_class(_STATUS_CSS.get(check.status, "dim-label"))
        row.add_prefix(icon)

        if check.detail:
            label = Gtk.Label(label=check.detail, xalign=0)
            label.set_wrap(True)
            label.set_selectable(True)
            label.set_natural_wrap_mode(Gtk.NaturalWrapMode.WORD)
            detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            detail_box.set_margin_top(8)
            detail_box.set_margin_bottom(10)
            detail_box.set_margin_start(12)
            detail_box.set_margin_end(12)
            detail_box.append(label)
            row.add_row(detail_box)

        if check.fix_id in health.DOTFILES_SYNC_FIXES:
            for fix_id in health.DOTFILES_SYNC_FIXES:
                self._add_system_fix_button(row, check, fix_id)
        elif check.fix_id and check.fix_risk in ("safe", "needs_apply"):
            self._add_system_fix_button(row, check, check.fix_id)
        elif check.command:
            button = Gtk.Button(label="Copy command")
            button.set_valign(Gtk.Align.CENTER)
            if check.fix_label:
                button.set_tooltip_text(check.fix_label)
            button.connect(
                "clicked",
                lambda *_args, command=check.command: self._copy_system_command(
                    command
                ),
            )
            row.add_suffix(button)
        return row

    def _add_system_fix_button(self, row, check, fix_id: str):
        meta = health.fix_meta(fix_id)
        label = meta.get("label") or check.fix_label or "Fix"
        risk = meta.get("risk") or check.fix_risk
        if risk not in ("safe", "needs_apply"):
            return
        button = Gtk.Button(label=label)
        button.set_valign(Gtk.Align.CENTER)
        description = health.fix_description(fix_id)
        if description:
            button.set_tooltip_text(description)
        button.connect(
            "clicked",
            lambda *_args, item=check, target=fix_id: (
                self._on_system_fix_clicked(item, target)
            ),
        )
        row.add_suffix(button)

    # ---- Fix actions ---------------------------------------------------

    def _on_system_fix_clicked(
        self, check: health.CheckResult, fix_id: str | None = None
    ):
        if self._system_fix_running:
            self.toast("A fix is already running")
            return
        target = fix_id or check.fix_id or ""
        meta = health.fix_meta(target)
        label = meta.get("label") or check.fix_label or "Fix"
        risk = meta.get("risk") or check.fix_risk
        if risk == "needs_apply":
            self._confirm_system_fix(check, target, label)
            return
        self._start_system_fix(target, label)

    def _confirm_system_fix(
        self, check: health.CheckResult, fix_id: str, label: str
    ):
        description = health.fix_description(fix_id)
        body = description or check.summary
        dialog = Adw.AlertDialog.new(
            f"Run {label}?",
            body,
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("fix", label)
        dialog.set_response_appearance(
            "fix", Adw.ResponseAppearance.SUGGESTED
        )
        dialog.set_default_response("fix")
        dialog.set_close_response("cancel")
        dialog.connect(
            "response",
            lambda _dialog, response: self._on_system_fix_response(
                response, fix_id, label
            ),
        )
        dialog.present(self)

    def _on_system_fix_response(
        self, response: str, fix_id: str, label: str
    ):
        if response != "fix":
            return False
        self._start_system_fix(fix_id, label)
        return False

    def _start_system_fix(self, fix_id: str, label: str):
        if self._system_fix_running or not fix_id:
            return
        self._system_fix_running = True
        self.system_recheck_button.set_sensitive(False)
        self.toast(f"{label}…")
        threading.Thread(
            target=self._system_fix_worker,
            args=(fix_id,),
            daemon=True,
        ).start()

    def _system_fix_worker(self, fix_id: str):
        result: health.FixResult | None = None
        error = ""
        try:
            result = health.apply_fix(fix_id, self.settings_path)
        except Exception as exc:  # noqa: BLE001 - report anything to the UI
            error = str(exc)
        GLib.idle_add(self._system_fix_done, result, error)

    def _system_fix_done(self, result, error: str):
        self._system_fix_running = False
        if error:
            self.toast(f"Fix failed: {error}")
        elif result is None:
            self.toast("Fix failed")
        elif result.ok:
            self.toast(result.message)
        else:
            self.toast(f"Fix failed: {result.message}")
        self.refresh_system_checks()
        return False

    def _copy_system_command(self, command: str):
        display = Gdk.Display.get_default()
        if display is None:
            self.toast("Clipboard is unavailable")
            return
        try:
            display.get_clipboard().set(command)
        except Exception:  # noqa: BLE001 - clipboard is best effort
            self.toast("Could not copy the command")
            return
        self.toast("Command copied")
