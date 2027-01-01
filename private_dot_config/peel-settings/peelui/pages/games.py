"""Games page: launch-game desktop entries and per-game Wine options."""

from __future__ import annotations

import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from peelgen import games as game_lib  # noqa: E402


class GamesPageMixin:
    def build_games_page(self):
        self.games: list[game_lib.Game] = []
        self.games_rows: list[Gtk.Widget] = []
        page = self.make_page([self.build_games_group()])
        self._refresh_games()
        return page

    def build_games_group(self):
        group = Adw.PreferencesGroup(
            title="Games",
            description=(
                "Manage Wine games launched with launch-game. Changes are "
                "saved immediately to ~/.config/game-launcher/config.json "
                "and desktop entries in ~/.local/share/applications."
            ),
        )
        self.games_group = group

        add_row = Adw.ActionRow(
            title="Add game",
            subtitle=(
                "Create a desktop entry and launch options such as "
                "prime-run, MangoHud, GameMode and --skip-launcher"
            ),
        )
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.set_valign(Gtk.Align.CENTER)
        self.games_refresh_button = Gtk.Button.new_from_icon_name(
            "view-refresh-symbolic"
        )
        self.games_refresh_button.add_css_class("flat")
        self.games_refresh_button.set_tooltip_text(
            "Reload games from launch-game config and desktop entries"
        )
        self.games_refresh_button.connect(
            "clicked", lambda *_: self._refresh_games()
        )
        self.games_add_button = Gtk.Button(label="Add Game")
        self.games_add_button.connect(
            "clicked", lambda *_: self._open_game_dialog(None)
        )
        toolbar.append(self.games_refresh_button)
        toolbar.append(self.games_add_button)
        add_row.add_suffix(toolbar)
        group.add(add_row)

        self.games_list = Gtk.ListBox()
        self.games_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.games_list.add_css_class("boxed-list")
        list_wrap = Adw.PreferencesRow()
        list_wrap.set_activatable(False)
        list_wrap.set_selectable(False)
        list_wrap.set_child(self.games_list)
        group.add(list_wrap)
        return group

    def populate_games(self, _settings: dict):
        if hasattr(self, "games_list"):
            self._refresh_games()

    # ---- List ---------------------------------------------------------

    def _refresh_games(self) -> None:
        if not hasattr(self, "games_list"):
            return
        self.games = game_lib.list_games()
        self._rebuild_games_list()

    @staticmethod
    def _game_icon(game: game_lib.Game) -> Gtk.Image:
        icon = str(game.icon or "applications-games")
        candidate = (
            Path(icon).expanduser()
            if icon.startswith(("/", "~"))
            else None
        )
        if candidate is not None and candidate.is_file():
            image = Gtk.Image.new_from_file(str(candidate))
        else:
            image = Gtk.Image.new_from_icon_name(icon or "applications-games")
        image.set_pixel_size(32)
        image.set_valign(Gtk.Align.CENTER)
        return image

    def _game_row(self, index: int, game: game_lib.Game) -> Adw.ActionRow:
        missing = not Path(game.exe).expanduser().is_file()
        subtitle = f"{game.exe} · {game.options_summary()}"
        if missing:
            subtitle = f"{game.exe} (executable not found) · {game.options_summary()}"
        row = Adw.ActionRow(title=game.name, subtitle=subtitle)
        row.set_tooltip_text(
            f"Executable: {game.exe}\n"
            f"Wine prefix: {game.prefix}\n"
            f"Wine binary: {game.wine_bin}\n"
            f"Options: {game.options_summary()}\n"
            f"Desktop entry: {game.desktop_id or 'none'}"
        )
        row.add_prefix(self._game_icon(game))

        launch = Gtk.Button.new_from_icon_name(
            "media-playback-start-symbolic"
        )
        launch.add_css_class("flat")
        launch.set_valign(Gtk.Align.CENTER)
        launch.set_tooltip_text("Launch this game now")
        launch.connect(
            "clicked", lambda *_args, i=index: self._launch_game_by_index(i)
        )
        edit = Gtk.Button.new_from_icon_name("document-edit-symbolic")
        edit.add_css_class("flat")
        edit.set_valign(Gtk.Align.CENTER)
        edit.set_tooltip_text("Edit game")
        edit.connect(
            "clicked", lambda *_args, i=index: self._open_game_dialog(i)
        )
        delete = Gtk.Button.new_from_icon_name("user-trash-symbolic")
        delete.add_css_class("flat")
        delete.set_valign(Gtk.Align.CENTER)
        delete.set_tooltip_text("Remove game")
        delete.connect(
            "clicked", lambda *_args, i=index: self._confirm_remove_game(i)
        )
        row.add_suffix(launch)
        row.add_suffix(edit)
        row.add_suffix(delete)
        return row

    def _rebuild_games_list(self) -> None:
        for row in self.games_rows:
            self.games_list.remove(row)
        self.games_rows = []
        for index, game in enumerate(self.games):
            row = self._game_row(index, game)
            self.games_list.append(row)
            self.games_rows.append(row)
        if not self.games:
            empty = Adw.ActionRow(
                title="No games yet",
                subtitle="Click Add Game to create a launch-game desktop entry",
            )
            empty.set_activatable(False)
            empty.set_selectable(False)
            self.games_list.append(empty)
            self.games_rows.append(empty)
        if hasattr(self, "games_group"):
            self.games_group.set_title(f"Games ({len(self.games)})")

    # ---- Actions ------------------------------------------------------

    def _launch_game_by_index(self, index: int) -> None:
        if not (0 <= index < len(self.games)):
            return
        game = self.games[index]
        if not Path(game.exe).expanduser().is_file():
            self.toast(f"Executable not found: {game.exe}")
            return
        command = game_lib.launch_command(game)
        if command is None:
            self.toast(
                "launch-game was not found in ~/.local/bin or on PATH"
            )
            return
        try:
            subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                cwd=str(Path.home()),
            )
        except OSError as exc:
            self.toast(f"Could not launch {game.name}: {exc}")
            return
        self.toast(f"Launching {game.name}…")

    def _confirm_remove_game(self, index: int) -> None:
        if not (0 <= index < len(self.games)):
            return
        game = self.games[index]
        dialog = Adw.AlertDialog.new(
            "Remove game?",
            (
                f"Delete the desktop entry and launch-game settings for "
                f"{game.name}?\n\nThe game files themselves are not touched."
            ),
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance(
            "remove", Adw.ResponseAppearance.DESTRUCTIVE
        )
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_dialog, response):
            if response == "remove":
                try:
                    removed = game_lib.delete_game(game)
                except (OSError, ValueError) as exc:
                    self.toast(f"Could not remove game: {exc}")
                    return False
                self._refresh_games()
                self.toast(
                    f"Removed {game.name}"
                    if removed
                    else f"No files found for {game.name}"
                )
            return False

        dialog.connect("response", on_response)
        dialog.present(self)

    def _open_game_dialog(self, index: int | None) -> None:
        editing = index is not None and 0 <= index < len(self.games)
        original = self.games[index] if editing else None
        config = game_lib.load_launcher_config()
        paths = {
            **game_lib.DEFAULT_PATHS,
            **(
                config.get("paths")
                if isinstance(config.get("paths"), dict)
                else {}
            ),
        }
        features = {
            **game_lib.DEFAULT_FEATURES,
            **(
                config.get("features")
                if isinstance(config.get("features"), dict)
                else {}
            ),
        }

        dialog = Adw.Dialog()
        dialog.set_title("Edit game" if editing else "Add game")
        dialog.set_content_width(580)
        dialog.set_content_height(610)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: dialog.close())
        header.pack_start(cancel)
        save = Gtk.Button(label="Save" if editing else "Add")
        save.add_css_class("suggested-action")
        header.pack_end(save)
        toolbar.add_top_bar(header)
        dialog.set_child(toolbar)

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Game",
            description=(
                "Saving creates or updates the launch-game desktop entry and "
                "per-game launch options."
            ),
        )
        name_row = Adw.EntryRow(title="Name")
        exe_row = Adw.EntryRow(title="Executable path")
        browse = Gtk.Button(label="Browse…")
        browse.set_valign(Gtk.Align.CENTER)
        exe_row.add_suffix(browse)
        prefix_row = Adw.EntryRow(title="Wine prefix")
        wine_row = Adw.EntryRow(title="Wine binary")
        icon_row = Adw.EntryRow(title="Icon (theme name or path)")
        group.add(name_row)
        group.add(exe_row)
        group.add(prefix_row)
        group.add(wine_row)
        group.add(icon_row)
        page.add(group)

        options_group = Adw.PreferencesGroup(title="Launch options")
        prime_switch = Adw.SwitchRow(
            title="Use prime-run",
            subtitle="Launch through NVIDIA PRIME offload",
        )
        mangohud_switch = Adw.SwitchRow(
            title="Use MangoHud",
            subtitle="Show the MangoHud performance overlay",
        )
        gamemode_switch = Adw.SwitchRow(
            title="Use GameMode",
            subtitle="Launch through gamemoderun",
        )
        skip_switch = Adw.SwitchRow(
            title="Pass --skip-launcher",
            subtitle="Append --skip-launcher to the game command",
        )
        for row in (
            prime_switch,
            mangohud_switch,
            gamemode_switch,
            skip_switch,
        ):
            options_group.add(row)
        error = Gtk.Label(xalign=0)
        error.set_wrap(True)
        error.add_css_class("error")
        error.set_visible(False)
        options_group.add(error)
        page.add(options_group)
        toolbar.set_content(page)

        if original is not None:
            name_row.set_text(original.name)
            exe_row.set_text(original.exe)
            prefix_row.set_text(original.prefix)
            wine_row.set_text(original.wine_bin)
            icon_row.set_text(original.icon)
            prime_switch.set_active(original.use_prime)
            mangohud_switch.set_active(original.use_mangohud)
            gamemode_switch.set_active(original.use_gamemode)
            skip_switch.set_active(original.skip_launcher)
        else:
            prefix_row.set_text(
                str(
                    paths.get("default_prefix")
                    or game_lib.DEFAULT_PATHS["default_prefix"]
                )
            )
            wine_row.set_text(str(paths.get("wine_bin") or "wine"))
            icon_row.set_text("applications-games")
            prime_switch.set_active(bool(features.get("use_prime", True)))
            mangohud_switch.set_active(
                bool(features.get("use_mangohud", True))
            )
            gamemode_switch.set_active(
                bool(features.get("use_gamemode", True))
            )
            skip_switch.set_active(bool(features.get("skip_launcher", False)))

        def on_browse(_button):
            file_dialog = Gtk.FileDialog()
            file_dialog.set_title("Choose game executable")

            def on_open(dialog_ref, result):
                try:
                    gfile = dialog_ref.open_finish(result)
                except GLib.Error:
                    return
                if gfile is None:
                    return
                path = gfile.get_path()
                if not path:
                    return
                exe_row.set_text(path)
                if not name_row.get_text().strip():
                    name_row.set_text(
                        game_lib.split_identifier(Path(path).name).title()
                    )

            file_dialog.open(self, None, on_open)

        browse.connect("clicked", on_browse)

        def on_save(*_args):
            try:
                saved = game_lib.save_game(
                    name=name_row.get_text(),
                    exe=exe_row.get_text(),
                    prefix=prefix_row.get_text(),
                    wine_bin=wine_row.get_text(),
                    use_prime=prime_switch.get_active(),
                    use_mangohud=mangohud_switch.get_active(),
                    use_gamemode=gamemode_switch.get_active(),
                    skip_launcher=skip_switch.get_active(),
                    icon=icon_row.get_text(),
                    original=original,
                )
            except (ValueError, OSError) as exc:
                error.set_label(str(exc))
                error.set_visible(True)
                return
            dialog.close()
            self._refresh_games()
            self.toast(f"Saved {saved.name}")

        save.connect("clicked", on_save)
        name_row.connect("activate", on_save)
        exe_row.connect("activate", on_save)
        dialog.present(self)
