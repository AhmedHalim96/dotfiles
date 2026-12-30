"""Apps page: per-app theme integrations (terminal, editors, desktop, browser)."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

import gen_config as gen
from peelgen.common import normalize_domain

from ..widgets import NumberRow, TextRow, make_dropdown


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
                        self.build_strata_group(),
                    ],
                ),
                (
                    "browser",
                    "Browser",
                    [self.build_floorp_group()],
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

        self.strata_switch.set_active(
            bool(settings["apps"]["strata"].get("enabled", True))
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
        apps = dict(data.get("apps") or {})
        apps.update(
            {
                "kitty": {
                    "opacity": self.kitty_number_rows["opacity"].get_value(),
                    "font_size": self.kitty_number_rows["font_size"].get_value(),
                    "font_family": self.kitty_text_rows[
                        "font_family"
                    ].get_text_value(),
                },
                "strata": {
                    "enabled": self.strata_switch.get_active(),
                    "theme": "peel",
                },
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
            }
        )
        data["apps"] = apps
