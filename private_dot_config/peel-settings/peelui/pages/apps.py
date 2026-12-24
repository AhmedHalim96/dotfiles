"""The Apps tab: kitty, fuzzel, Yazi, Neovim, Zed, CopyQ, SwayNC, Strata,
GTK, Kvantum, gtklock, SDDM, Limine and Floorp."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

import gen_config as gen
from peelgen.common import normalize_domain

from ..integrations import system_sync_installed, system_sync_status
from ..widgets import NumberRow, TextRow, installed_gtk_themes, make_dropdown


class AppsPageMixin:
    def build_apps_page(self):
        return self.make_tabbed_page(
            "apps",
            [
                (
                    "terminal",
                    "Terminal",
                    [
                        self.build_kitty_group(),
                        self.build_fuzzel_group(),
                        self.build_starship_group(),
                    ],
                ),
                (
                    "editors",
                    "Editors",
                    [
                        self.build_yazi_group(),
                        self.build_neovim_group(),
                        self.build_zed_group(),
                    ],
                ),
                (
                    "desktop",
                    "Desktop",
                    [
                        self.build_copyq_group(),
                        self.build_swaync_group(),
                        self.build_strata_group(),
                    ],
                ),
                (
                    "theming",
                    "Theming",
                    [
                        self.build_gtk_group(),
                        self.build_kvantum_group(),
                        self.build_floorp_group(),
                    ],
                ),
                (
                    "system",
                    "System",
                    [
                        self.build_gtklock_group(),
                        self.build_sddm_group(),
                        self.build_limine_group(),
                    ],
                ),
            ]
        )

    def build_kitty_group(self):
        group = Adw.PreferencesGroup(
            title="kitty",
            description="The generated theme is included last in kitty.conf.",
        )
        kitty = self.settings["apps"]["kitty"]

        opacity = NumberRow(
            "Background opacity",
            "Terminal transparency",
            kitty["opacity"] * 100,
            0,
            100,
            5,
            0,
            lambda: self.mark_dirty("apps"),
            "%",
        )
        opacity.scale = 0.01
        self.kitty_number_rows["opacity"] = opacity
        group.add(opacity)

        size = NumberRow(
            "Font size",
            "Terminal font size",
            kitty["font_size"],
            6,
            40,
            0.5,
            1,
            lambda: self.mark_dirty("apps"),
            "pt",
        )
        self.kitty_number_rows["font_size"] = size
        group.add(size)

        family = TextRow(
            "Font family",
            kitty["font_family"],
            lambda: self.mark_dirty("apps"),
        )
        self.kitty_text_rows["font_family"] = family
        group.add(family)
        return group

    def build_fuzzel_group(self):
        group = Adw.PreferencesGroup(
            title="fuzzel",
            description="The generated theme is included last in fuzzel.ini.",
        )
        fuzzel = self.settings["apps"]["fuzzel"]

        font = TextRow("Font", fuzzel["font"], lambda: self.mark_dirty("apps"))
        self.fuzzel_text_rows["font"] = font
        group.add(font)

        icon = TextRow(
            "Icon theme", fuzzel["icon_theme"], lambda: self.mark_dirty("apps")
        )
        self.fuzzel_text_rows["icon_theme"] = icon
        group.add(icon)

        for key, title, subtitle, low, high, step in (
            ("width", "Width", "Launcher width in characters", 10, 200, 1),
            ("lines", "Lines", "Visible result rows", 1, 50, 1),
            ("border_width", "Border width", "Launcher outline", 0, 10, 1),
            ("border_radius", "Corner radius", "Launcher rounding", 0, 40, 1),
        ):
            row = NumberRow(
                title,
                subtitle,
                fuzzel[key],
                low,
                high,
                step,
                0,
                lambda: self.mark_dirty("apps"),
                "px" if "width" in key or "radius" in key else "",
            )
            self.fuzzel_number_rows[key] = row
            group.add(row)
        return group

    def build_strata_group(self):
        group = Adw.PreferencesGroup(
            title="Strata",
            description="Generates a Peel theme and selects it in settings.toml. Strata restarts to apply.",
        )
        self.strata_switch = Adw.SwitchRow(
            title="Use Peel theme",
            subtitle="Write themes/peel.toml and select it",
        )
        self.strata_switch.connect("notify::active", lambda *_: self.mark_dirty("apps"))
        group.add(self.strata_switch)

        row = Adw.ActionRow(
            title="Generated theme",
            subtitle="peel.toml follows the shared palette",
        )
        group.add(row)
        return group

    def build_gtk_group(self):
        group = Adw.PreferencesGroup(
            title="GTK",
            description=(
                "Theme, icons and font for GTK apps. Applied with gsettings "
                "and settings.ini at the next app launch or login."
            ),
        )
        gtk = self.settings["apps"]["gtk"]
        self.gtk_theme_names: list[str] = []

        self.gtk_switch = Adw.SwitchRow(
            title="Apply GTK settings",
            subtitle="Update gsettings, accent-color and ~/.config/gtk-* settings.ini",
        )
        self.gtk_switch.connect("notify::active", lambda *_: self.mark_dirty("apps"))
        group.add(self.gtk_switch)

        self.gtk_generate_switch = Adw.SwitchRow(
            title="Use generated Peel theme",
            subtitle=(
                "Generate ~/.local/share/themes/Peel-Dark and "
                "~/.config/gtk-4.0/peel-gtk.css from the palette"
            ),
        )
        self.gtk_generate_switch.connect(
            "notify::active", self._on_gtk_generate_toggled
        )
        group.add(self.gtk_generate_switch)

        theme_row = Adw.ActionRow(
            title="GTK theme",
            subtitle=(
                "Peel-Dark while generation is on; otherwise from "
                "~/.local/share/themes, ~/.themes or /usr/share/themes"
            ),
        )
        self.gtk_theme_dropdown = make_dropdown(
            installed_gtk_themes(gtk["theme"]), gtk["theme"]
        )
        self.gtk_theme_dropdown.connect(
            "notify::selected", lambda *_: self.mark_dirty("apps")
        )
        theme_row.add_suffix(self.gtk_theme_dropdown)
        group.add(theme_row)

        self.gtk_icon_row = TextRow(
            "Icon theme", gtk["icon_theme"], lambda: self.mark_dirty("apps")
        )
        group.add(self.gtk_icon_row)

        self.gtk_font_row = TextRow(
            "Font", gtk["font"], lambda: self.mark_dirty("apps")
        )
        group.add(self.gtk_font_row)

        self.gtk_dark_switch = Adw.SwitchRow(
            title="Prefer dark",
            subtitle="Set the GTK colour scheme to dark",
        )
        self.gtk_dark_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.gtk_dark_switch)
        return group

    def build_kvantum_group(self):
        group = Adw.PreferencesGroup(
            title="Qt (Kvantum)",
            description=(
                "Generates a Kvantum theme from the palette and selects it in "
                "kvantum.kvconfig. Qt apps load it on next launch."
            ),
        )
        self.kvantum_switch = Adw.SwitchRow(
            title="Use generated Peel Qt theme",
            subtitle=(
                "Writes ~/.config/Kvantum/Peel/ and kvantum.kvconfig; disabling "
                "restores KvArcDark"
            ),
        )
        self.kvantum_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.kvantum_switch)
        return group

    def _on_gtk_generate_toggled(self, *_args):
        current = self.settings["apps"]["gtk"].get("theme", "Peel-Dark")
        self._sync_gtk_theme_lock(current)
        self.mark_dirty("apps")

    def _sync_gtk_theme_lock(self, current: str):
        generate = self.gtk_generate_switch.get_active()
        themes = installed_gtk_themes(current)
        self.gtk_theme_names = themes
        self.gtk_theme_dropdown.set_model(Gtk.StringList.new(themes))
        self.gtk_theme_dropdown.set_sensitive(not generate)
        selected = "Peel-Dark" if generate else current
        if selected not in themes:
            selected = themes[0]
        self.gtk_theme_dropdown.set_selected(themes.index(selected))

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

    def build_yazi_group(self):
        group = Adw.PreferencesGroup(
            title="Yazi",
            description="Generates ~/.config/yazi/theme.toml from the shared palette.",
        )
        self.yazi_switch = Adw.SwitchRow(
            title="Apply Peel theme",
            subtitle="Yazi reads the theme when it starts",
        )
        self.yazi_switch.connect("notify::active", lambda *_: self.mark_dirty("apps"))
        group.add(self.yazi_switch)
        return group

    def build_neovim_group(self):
        group = Adw.PreferencesGroup(
            title="Neovim / LazyVim",
            description=(
                "Base16 palette for Neovim and LazyVim, "
                "live-reloaded on apply."
            ),
        )
        self.nvim_switch = Adw.SwitchRow(
            title="Apply Peel theme",
            subtitle=(
                "Writes colors/peel.lua and auto-loads it "
                "from plugin/peel-theme.lua"
            ),
        )
        self.nvim_switch.connect("notify::active", lambda *_: self.mark_dirty("apps"))
        group.add(self.nvim_switch)

        self.nvim_transparent_switch = Adw.SwitchRow(
            title="Transparent background",
            subtitle="Let the terminal background show through",
        )
        self.nvim_transparent_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.nvim_transparent_switch)

        row = Adw.ActionRow(
            title="Generated colorscheme",
            subtitle="~/.config/nvim/colors/peel.lua",
        )
        group.add(row)

        hint = Adw.ActionRow(
            title="Manual switch",
            subtitle="Run :colorscheme peel at any time",
        )
        group.add(hint)
        return group

    def build_zed_group(self):
        group = Adw.PreferencesGroup(
            title="Zed",
            description=(
                "Generates a local Zed theme from the shared palette. Pick "
                "the Peel theme in Zed's theme selector (ctrl-k ctrl-t)."
            ),
        )
        self.zed_switch = Adw.SwitchRow(
            title="Apply Peel theme",
            subtitle="Writes ~/.config/zed/themes/peel.json",
        )
        self.zed_switch.connect("notify::active", lambda *_: self.mark_dirty("apps"))
        group.add(self.zed_switch)

        row = Adw.ActionRow(
            title="Generated theme",
            subtitle="Peel Dark / Peel Light follows the palette brightness",
        )
        group.add(row)
        return group

    def build_starship_group(self):
        group = Adw.PreferencesGroup(
            title="Starship",
            description=(
                "Generates ~/.config/starship.toml from the shared palette. "
                "Starship reads it at the next prompt."
            ),
        )
        self.starship_switch = Adw.SwitchRow(
            title="Apply Peel prompt",
            subtitle="Palette-driven prompt with a built-in Peel palette",
        )
        self.starship_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.starship_switch)

        row = Adw.ActionRow(
            title="Generated prompt",
            subtitle="~/.config/starship.toml",
        )
        group.add(row)
        return group

    def build_copyq_group(self):
        group = Adw.PreferencesGroup(
            title="CopyQ",
            description="Clipboard manager colours from the shared palette. Loaded into the running CopyQ immediately.",
        )
        copyq = self.settings["apps"]["copyq"]

        self.copyq_switch = Adw.SwitchRow(
            title="Match CopyQ theme",
            subtitle="Writes themes/peel.ini and loads it with loadTheme()",
        )
        self.copyq_switch.connect("notify::active", lambda *_: self.mark_dirty("apps"))
        group.add(self.copyq_switch)

        accent_row = Adw.ActionRow(
            title="Accent", subtitle="Selected item, search match and notifications"
        )
        self.copyq_accent_dropdown = make_dropdown(
            ["Primary", "Secondary"],
            "Primary" if copyq["accent"] == "primary" else "Secondary",
        )
        self.copyq_accent_dropdown.connect(
            "notify::selected", lambda *_: self.mark_dirty("apps")
        )
        accent_row.add_suffix(self.copyq_accent_dropdown)
        group.add(accent_row)
        return group

    def build_swaync_group(self):
        group = Adw.PreferencesGroup(
            title="SwayNC",
            description="Notification colours are appended to style.css; geometry is written to config.json.",
        )
        swaync = self.settings["apps"]["swaync"]

        self.swaync_switch = Adw.SwitchRow(
            title="Apply Peel theme",
            subtitle="Reloads CSS and config with swaync-client",
        )
        self.swaync_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.swaync_switch)

        self.swaync_number_rows = {}

        def number(key, title, subtitle, low, high, step, digits, suffix=""):
            row = NumberRow(
                title,
                subtitle,
                swaync[key],
                low,
                high,
                step,
                digits,
                lambda: self.mark_dirty("apps"),
                suffix,
            )
            self.swaync_number_rows[key] = row
            group.add(row)

        for key, title, values in (
            ("position_x", "Horizontal position", ("left", "right")),
            ("position_y", "Vertical position", ("top", "bottom")),
        ):
            row = Adw.ActionRow(title=title)
            dropdown = make_dropdown(list(values), swaync[key])
            dropdown.connect("notify::selected", lambda *_: self.mark_dirty("apps"))
            setattr(self, f"swaync_{key}_dropdown", dropdown)
            row.add_suffix(dropdown)
            group.add(row)

        number("width", "Panel width", "Control center width", 200, 1600, 10, 0, "px")
        number(
            "height", "Panel height", "Control center height", 200, 1600, 10, 0, "px"
        )
        number(
            "notification_width",
            "Notification width",
            "Width of popup notifications",
            200,
            1600,
            10,
            0,
            "px",
        )
        number(
            "timeout",
            "Timeout",
            "Seconds before a notification hides",
            0,
            120,
            1,
            0,
            "s",
        )
        number(
            "border_radius",
            "Corner radius",
            "Notification rounding",
            0,
            40,
            1,
            0,
            "px",
        )

        opacity = NumberRow(
            "Panel opacity",
            "Background transparency",
            swaync["opacity"] * 100,
            0,
            100,
            5,
            0,
            lambda: self.mark_dirty("apps"),
            "%",
        )
        opacity.scale = 0.01
        self.swaync_number_rows["opacity"] = opacity
        group.add(opacity)
        return group

    def build_floorp_group(self):
        group = Adw.PreferencesGroup(
            title="Floorp",
            description="Chrome and page colours from the shared palette. Floorp applies them at its next launch; page theming uses the built-in dynamic engine.",
        )
        floorp = self.settings["apps"]["floorp"]

        self.floorp_switch = Adw.SwitchRow(
            title="Match browser chrome",
            subtitle="Writes chrome/peel-theme.css and imports it from userChrome.css",
        )
        self.floorp_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.floorp_switch)

        accent_row = Adw.ActionRow(
            title="Accent", subtitle="Selected tab and highlight colour"
        )
        self.floorp_accent_dropdown = make_dropdown(
            ["Primary", "Secondary"],
            "Primary" if floorp["accent"] == "primary" else "Secondary",
        )
        self.floorp_accent_dropdown.connect(
            "notify::selected", lambda *_: self.mark_dirty("apps")
        )
        accent_row.add_suffix(self.floorp_accent_dropdown)
        group.add(accent_row)

        profile_row = Adw.ActionRow(title="Profile", subtitle="Detected from profiles.ini")
        self.floorp_profile_label = Gtk.Label(label="", xalign=1)
        self.floorp_profile_label.add_css_class("dim-label")
        self.floorp_profile_label.set_ellipsize(3)
        self.floorp_profile_label.set_max_width_chars(34)
        profile_row.add_suffix(self.floorp_profile_label)
        group.add(profile_row)

        self.floorp_pages_switch = Adw.SwitchRow(
            title="Theme web pages",
            subtitle="Dynamic dark theming from the Peel palette; ignored sites keep their own styling",
        )
        self.floorp_pages_switch.connect(
            "notify::active", lambda *_: self.mark_dirty("apps")
        )
        group.add(self.floorp_pages_switch)

        self.floorp_ignore_rows: dict[str, Adw.ActionRow] = {}
        self.floorp_ignore_domains: list[str] = []
        self.floorp_ignore_expander = Adw.ExpanderRow(
            title="Ignored sites",
            subtitle="Sites that keep their own styling",
        )
        self.floorp_ignore_entry = Adw.EntryRow(
            title="Add domain (e.g. example.com)"
        )
        self.floorp_ignore_entry.set_show_apply_button(True)
        self.floorp_ignore_entry.connect("apply", self._add_floorp_ignore)
        self.floorp_ignore_entry.connect(
            "changed", lambda *_: self.floorp_ignore_entry.remove_css_class("error")
        )
        self.floorp_ignore_expander.add_row(self.floorp_ignore_entry)
        group.add(self.floorp_ignore_expander)
        return group

    def _floorp_ignore_row(self, domain: str) -> Adw.ActionRow:
        row = Adw.ActionRow(title=domain)
        remove = Gtk.Button.new_from_icon_name("window-close-symbolic")
        remove.set_tooltip_text(f"Remove {domain}")
        remove.add_css_class("flat")
        remove.set_valign(Gtk.Align.CENTER)
        remove.connect(
            "clicked",
            lambda _button, value=domain, widget=row: self._remove_floorp_ignore(
                value, widget
            ),
        )
        row.add_suffix(remove)
        return row

    def _append_floorp_ignore_row(self, domain: str) -> None:
        row = self._floorp_ignore_row(domain)
        self.floorp_ignore_rows[domain] = row
        self.floorp_ignore_expander.add_row(row)

    def _update_floorp_ignore_subtitle(self) -> None:
        count = len(self.floorp_ignore_domains)
        if count:
            noun = "site" if count == 1 else "sites"
            detail = f"{count} ignored {noun} using their own styling"
        else:
            detail = "Sites that keep their own styling"
        self.floorp_ignore_expander.set_subtitle(detail)

    def _add_floorp_ignore(self, *_args) -> None:
        raw = self.floorp_ignore_entry.get_text()
        domain = normalize_domain(raw)
        if domain is None:
            if raw.strip():
                self.floorp_ignore_entry.add_css_class("error")
            return
        self.floorp_ignore_entry.set_text("")
        self.floorp_ignore_entry.remove_css_class("error")
        if domain in self.floorp_ignore_rows:
            return
        self.floorp_ignore_domains.append(domain)
        self._append_floorp_ignore_row(domain)
        self._update_floorp_ignore_subtitle()
        self.mark_dirty("apps")

    def _remove_floorp_ignore(self, domain: str, row: Adw.ActionRow) -> None:
        if domain in self.floorp_ignore_domains:
            self.floorp_ignore_domains.remove(domain)
        self.floorp_ignore_rows.pop(domain, None)
        self.floorp_ignore_expander.remove(row)
        self._update_floorp_ignore_subtitle()
        self.mark_dirty("apps")

    # ---- Populate / Collect -----------------------------------------

    def populate_apps(self, settings: dict):
        kitty = settings["apps"]["kitty"]
        for key, row in self.kitty_number_rows.items():
            row.set_value(kitty.get(key, 0))
        for key, row in self.kitty_text_rows.items():
            row.set_text_value(kitty.get(key, ""))

        fuzzel = settings["apps"]["fuzzel"]
        for key, row in self.fuzzel_number_rows.items():
            row.set_value(fuzzel.get(key, 0))
        for key, row in self.fuzzel_text_rows.items():
            row.set_text_value(fuzzel.get(key, ""))

        self.strata_switch.set_active(
            bool(settings["apps"]["strata"].get("enabled", True))
        )

        gtk = settings["apps"]["gtk"]
        self.gtk_switch.set_active(bool(gtk.get("enabled", True)))
        self.gtk_generate_switch.set_active(bool(gtk.get("generate", True)))
        self._sync_gtk_theme_lock(gtk.get("theme", "Peel-Dark"))
        self.gtk_icon_row.set_text_value(gtk.get("icon_theme", ""))
        self.gtk_font_row.set_text_value(gtk.get("font", ""))
        self.gtk_dark_switch.set_active(bool(gtk.get("dark", True)))
        self.kvantum_switch.set_active(
            bool((settings["apps"].get("kvantum") or {}).get("enabled", True))
        )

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

        yazi = settings["apps"]["yazi"]
        self.yazi_switch.set_active(bool(yazi.get("enabled", True)))

        nvim = settings["apps"]["nvim"]
        self.nvim_switch.set_active(bool(nvim.get("enabled", True)))
        self.nvim_transparent_switch.set_active(bool(nvim.get("transparent", True)))

        zed = settings["apps"]["zed"]
        self.zed_switch.set_active(bool(zed.get("enabled", True)))

        starship = settings["apps"]["starship"]
        self.starship_switch.set_active(bool(starship.get("enabled", True)))

        copyq = settings["apps"]["copyq"]
        self.copyq_switch.set_active(bool(copyq.get("enabled", True)))
        self.copyq_accent_dropdown.set_selected(
            0 if copyq.get("accent", "primary") == "primary" else 1
        )

        swaync = settings["apps"]["swaync"]
        self.swaync_switch.set_active(bool(swaync.get("enabled", True)))
        self.swaync_position_x_dropdown.set_selected(
            ("left", "right").index(swaync["position_x"])
        )
        self.swaync_position_y_dropdown.set_selected(
            ("top", "bottom").index(swaync["position_y"])
        )
        for key, row in self.swaync_number_rows.items():
            row.set_value(swaync.get(key, 0))

        floorp = settings["apps"]["floorp"]
        self.floorp_switch.set_active(bool(floorp.get("enabled", True)))
        self.floorp_accent_dropdown.set_selected(
            0 if floorp.get("accent", "primary") == "primary" else 1
        )
        profile = gen.floorp_profile_dirs(
            Path.home() / ".floorp", floorp.get("profile", "")
        )
        self.floorp_profile_label.set_text(profile.name if profile else "not found")
        self.floorp_pages_switch.set_active(bool(floorp.get("pages", True)))
        self.floorp_ignore_entry.set_text("")
        self.floorp_ignore_entry.remove_css_class("error")
        for row in list(self.floorp_ignore_rows.values()):
            self.floorp_ignore_expander.remove(row)
        self.floorp_ignore_rows.clear()
        self.floorp_ignore_domains = list(floorp.get("page_ignore", []))
        for domain in self.floorp_ignore_domains:
            self._append_floorp_ignore_row(domain)
        self._update_floorp_ignore_subtitle()
        self.floorp_ignore_expander.set_expanded(False)

    def collect_apps(self, data: dict):
        gtk_generate = self.gtk_generate_switch.get_active()
        if gtk_generate:
            gtk_theme = "Peel-Dark"
        else:
            selected = self.gtk_theme_dropdown.get_selected()
            themes = self.gtk_theme_names
            gtk_theme = (
                themes[selected]
                if 0 <= selected < len(themes)
                else self.settings["apps"]["gtk"].get("theme", "Peel-Dark")
            )

        data["apps"] = {
            "kitty": {
                "opacity": self.kitty_number_rows["opacity"].get_value(),
                "font_size": self.kitty_number_rows["font_size"].get_value(),
                "font_family": self.kitty_text_rows[
                    "font_family"
                ].get_text_value(),
            },
            "fuzzel": {
                "font": self.fuzzel_text_rows["font"].get_text_value(),
                "icon_theme": self.fuzzel_text_rows[
                    "icon_theme"
                ].get_text_value(),
                "width": round(self.fuzzel_number_rows["width"].get_value()),
                "lines": round(self.fuzzel_number_rows["lines"].get_value()),
                "border_width": round(
                    self.fuzzel_number_rows["border_width"].get_value()
                ),
                "border_radius": round(
                    self.fuzzel_number_rows["border_radius"].get_value()
                ),
            },
            "strata": {
                "enabled": self.strata_switch.get_active(),
                "theme": "peel",
            },
            "gtk": {
                "enabled": self.gtk_switch.get_active(),
                "generate": gtk_generate,
                "theme": gtk_theme,
                "icon_theme": self.gtk_icon_row.get_text_value(),
                "font": self.gtk_font_row.get_text_value(),
                "dark": self.gtk_dark_switch.get_active(),
            },
            "kvantum": {"enabled": self.kvantum_switch.get_active()},
            "gtklock": {"enabled": self.gtklock_switch.get_active()},
            "sddm": {"enabled": self.sddm_switch.get_active()},
            "limine": {"enabled": self.limine_switch.get_active()},
            "yazi": {"enabled": self.yazi_switch.get_active()},
            "nvim": {
                "enabled": self.nvim_switch.get_active(),
                "transparent": self.nvim_transparent_switch.get_active(),
            },
            "zed": {"enabled": self.zed_switch.get_active()},
            "starship": {"enabled": self.starship_switch.get_active()},
            "copyq": {
                "enabled": self.copyq_switch.get_active(),
                "accent": "primary"
                if self.copyq_accent_dropdown.get_selected() == 0
                else "secondary",
            },
            "floorp": {
                "enabled": self.floorp_switch.get_active(),
                "profile": self.settings["apps"]["floorp"].get("profile", ""),
                "accent": "primary"
                if self.floorp_accent_dropdown.get_selected() == 0
                else "secondary",
                "pages": self.floorp_pages_switch.get_active(),
                "page_ignore": list(self.floorp_ignore_domains),
            },
            "swaync": {
                "enabled": self.swaync_switch.get_active(),
                "position_x": ("left", "right")[
                    self.swaync_position_x_dropdown.get_selected()
                ],
                "position_y": ("top", "bottom")[
                    self.swaync_position_y_dropdown.get_selected()
                ],
                "width": round(
                    self.swaync_number_rows["width"].get_value()
                ),
                "height": round(
                    self.swaync_number_rows["height"].get_value()
                ),
                "notification_width": round(
                    self.swaync_number_rows["notification_width"].get_value()
                ),
                "timeout": round(
                    self.swaync_number_rows["timeout"].get_value()
                ),
                "opacity": self.swaync_number_rows["opacity"].get_value(),
                "border_radius": round(
                    self.swaync_number_rows["border_radius"].get_value()
                ),
            },
        }
