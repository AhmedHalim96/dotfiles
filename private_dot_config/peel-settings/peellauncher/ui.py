"""GTK4 layer-shell interface for Peel Launcher."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Gtk4LayerShell, Pango  # noqa: E402

from .layout import placement_margins, resolve_placement  # noqa: E402
from . import options as launcher_options  # noqa: E402
from .options import LauncherOptions, UsageError  # noqa: E402

from .ui_common import (  # noqa: E402
    APP_ID,
    DEFAULT_CONFIG,
    DEFAULT_STYLE,
    DEFAULT_LAUNCHER,
    FALLBACK_CSS,
    ROW_HEIGHT,
    DMENU_ROW_HEIGHT,
    RESULT_BATCH_SIZE,
    PANEL_CHROME_ALLOWANCE,
    PANEL_BOTTOM_MARGIN,
    _css_escape,
    configure_password_entry,
    font_override_css,
    _ANCHOR_ALIGN,
    load_launcher_config,
    _connector,
    _mmsg_socket_cursor_monitor,
    cursor_monitor_name,
)
from .launcher_results import _LauncherResultsMixin  # noqa: E402
from .launcher_window import _LauncherWindowMixin  # noqa: E402


class LauncherApplication(
    _LauncherWindowMixin,
    _LauncherResultsMixin,
    Gio.Application,
):
    def __init__(
        self,
        config: dict,
        style_path: Path,
        options: LauncherOptions | None = None,
        dmenu_entries: list[dmenu.DmenuEntry] | None = None,
        service_mode: bool = False,
    ):
        effective_options = options or LauncherOptions()
        dmenu_mode = effective_options.mode == "dmenu"
        # Use Gio.Application (not Gtk.Application): Gtk.Application's
        # startup registers with GTK's icon machinery and scans the full icon
        # theme before the first window can map, adding hundreds of
        # milliseconds on large SVG themes. Gio.Application still provides
        # single-instance activation for app mode, while dmenu pipelines stay
        # independent so stdin/stdout and exit codes are preserved. The warm
        # service owns its socket instead of D-Bus activation.
        super().__init__(
            application_id=None if (dmenu_mode or service_mode) else APP_ID,
            flags=(
                Gio.ApplicationFlags.NON_UNIQUE
                if (dmenu_mode or service_mode)
                else Gio.ApplicationFlags.FLAGS_NONE
            ),
        )
        self.config = config
        self.style_path = style_path
        self.options = effective_options
        self.dmenu_entries = list(dmenu_entries or [])
        self.service_mode = service_mode
        self.service_server = None
        self._service_ready = False
        self._active_response = None
        self._base_entries: list[apps.AppEntry] | None = None
        self._action_entries: list[apps.AppEntry] | None = None
        self._path_entries: list[apps.AppEntry] | None = None
        self._path_names_cache: set[str] = set()
        self._index_dirty = True
        self._index_monitors: list = []
        self._config_signature = None
        self._css_provider: Gtk.CssProvider | None = None
        self._font_provider: Gtk.CssProvider | None = None
        self.window: Gtk.Window | None = None
        self.panel: Gtk.Box | None = None
        self.search_row: Gtk.Box | None = None
        self.separator: Gtk.Box | None = None
        self.prompt_label: Gtk.Label | None = None
        self.entry: Gtk.Entry | None = None
        self.footer_label: Gtk.Label | None = None
        self.listbox: Gtk.ListBox | None = None
        self.scroller: Gtk.ScrolledWindow | None = None
        self.empty_label: Gtk.Label | None = None
        self.results: list[object] = []
        self.rows: list[Gtk.ListBoxRow] = []
        self.history: dict = {}
        self.selected_index = 0
        self.history_path: Path | None = None
        self.result_text: str | None = None
        self.result_code = 1 if self.options.mode == "dmenu" else 0
        self._entries: list[apps.AppEntry] = []
        self._path_names: set[str] = set()
        self._load_more_scheduled = False
        self._result_generation = 0
        self._entries_loaded = False
        self._load_source_id: int | None = None
        self._configured_lines = 12
        self._vertical_available = 1080
        self._visible_lines = 12
        self._held = False
        self._style_loaded = False
        self._row_build_guard = False
        self._loading = False
        self._initial_select_pending = True
        self._auto_select_scheduled = False
        self._pointer_guard = True
        self._pointer_guard_pos: tuple[float, float] | None = None
        self._icon_cache: dict[str, str | None] = {}
        self._icon_resolver: IconResolver | None = None

    def _ensure_style(self, *, force: bool = False) -> None:
        if self._style_loaded and not force:
            return
        display = Gdk.Display.get_default()
        if display is None:
            return
        self._style_loaded = True
        css = FALLBACK_CSS
        try:
            css = self.style_path.read_text(encoding="utf-8")
        except OSError:
            pass
        if self._css_provider is None:
            self._css_provider = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(
                display,
                self._css_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
        self._css_provider.load_from_data(css.encode("utf-8"), -1)
        font_css = font_override_css(str(self.config.get("font") or ""))
        if self._font_provider is None:
            self._font_provider = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(
                display,
                self._font_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1,
            )
        self._font_provider.load_from_data(
            (font_css or "/* no font override */").encode("utf-8"), -1
        )

    def do_activate(self) -> None:  # noqa: N802 - GObject vfunc
        if not self._held:
            self.hold()
            self._held = True
            self._ensure_style()
        if self.service_mode:
            if not self._service_ready:
                self._setup_service()
            return
        if self.window is not None and self.window.get_visible():
            self._cancel()
            return
        self.show_launcher()

    def _config_signature_value(self) -> tuple:
        signature = [str(self.style_path)]
        for path in (self.style_path,):
            try:
                stat = path.stat()
                signature.extend([stat.st_mtime_ns, stat.st_size])
            except OSError:
                signature.extend([None, None])
        return tuple(signature)

    def _setup_service(self) -> None:
        self._refresh_warm_index(force=True)
        self._ensure_style()
        self._config_signature = self._config_signature_value()
        monitor, monitor_w, monitor_h = self._monitor_and_size()
        if self.window is None:
            self._create_window()
        self._configure_window(
            monitor, monitor_w, monitor_h, _connector(monitor)
        )
        # Realize the hidden layer-shell surface now so the first user launch
        # does not pay setup that can happen at login time.
        if self.window is not None:
            try:
                self.window.realize()
            except Exception:  # noqa: BLE001 - optional warm-up
                pass
        self._service_ready = True
        if self.service_server is not None:
            try:
                self.service_server.start()
            except Exception as exc:  # noqa: BLE001 - e.g. another instance
                print(f"peel-launcher: could not start service: {exc}", file=sys.stderr)
                self.quit()

    def dispatch_service_request(self, argv, stdin_data, respond) -> bool:
        """Accept a request from the socket thread and run it on the GTK loop."""
        if not self._service_ready:
            return False

        def run() -> bool:
            try:
                self._handle_service_request(
                    list(argv), bytes(stdin_data), respond
                )
            except Exception as exc:  # noqa: BLE001 - report to the client
                self._active_response = None
                try:
                    self._hide_service_window()
                except Exception:  # noqa: BLE001 - best effort cleanup
                    pass
                respond(
                    {
                        "type": "final",
                        "code": 1,
                        "stdout": "",
                        "stderr": f"peel-launcher: {exc}\n",
                        "service_error": True,
                        "fallback": True,
                    }
                )
            return False

        GLib.idle_add(run)
        return True

    def _handle_service_request(
        self, args: list[str], stdin_data: bytes, respond
    ) -> None:
        def finish(code: int, stdout: str = "", stderr: str = "") -> None:
            respond(
                {
                    "type": "final",
                    "code": int(code),
                    "stdout": stdout,
                    "stderr": stderr,
                }
            )

        try:
            cli = launcher_options.parse_args(args)
        except UsageError as exc:
            finish(1, stderr=str(exc).removeprefix("error: ") + "\n")
            return
        if cli.show_help:
            finish(0, stdout=launcher_options.help_text())
            return
        if cli.show_version:
            from . import __version__

            finish(0, stdout=f"peel-launcher {__version__}\n")
            return
        if cli.check_config:
            if cli.config_path:
                error = launcher_options.check_config_file(cli.config_path)
            else:
                default_path = Path(
                    os.environ.get("PEEL_LAUNCHER_CONFIG", str(DEFAULT_CONFIG))
                )
                error = launcher_options.check_config_file(
                    default_path, missing_ok=True
                )
            config, _style, _ok = load_launcher_config()
            if error is None:
                try:
                    launcher_options.resolve_launcher_options(config, cli)
                except UsageError as exc:
                    error = str(exc).removeprefix("error: ")
            if error:
                finish(1, stderr=f"error: {error}\n")
            else:
                finish(0)
            return

        config, style_path, _ok = load_launcher_config()
        try:
            config, opts = launcher_options.resolve_launcher_options(
                config, cli
            )
        except UsageError as exc:
            finish(1, stderr=str(exc).removeprefix("error: ") + "\n")
            return

        dmenu_entries: list = []
        if opts.mode == "dmenu" and not opts.prompt_only:
            from . import dmenu

            if opts.no_run_if_empty and not stdin_data:
                finish(1)
                return
            dmenu_entries = dmenu.entries_from_options(stdin_data, opts)
            if opts.no_run_if_empty and not dmenu_entries:
                finish(1)
                return

        # Refresh style/config and desktop/PATH caches only when they changed.
        self._refresh_warm_index()
        signature = self._config_signature_value()
        changed = (
            self._config_signature is None
            or signature != self._config_signature
            or config != self.config
        )
        if changed:
            self._config_signature = signature
            self._icon_cache.clear()
            self._icon_resolver = None

        # A second activation while visible behaves like the old single
        # instance app: cancel the open launcher (and for app+app do not
        # reopen it). A dmenu request can replace an open launcher so scripts
        # always get a prompt.
        active = self._active_response is not None
        old_mode = self.options.mode
        if active:
            self._cancel()
            if opts.mode != "dmenu" and old_mode != "dmenu":
                finish(0)
                return

        self._active_response = respond
        self.config = config
        self.style_path = style_path
        self.options = opts
        if changed:
            self._ensure_style(force=True)
        self.dmenu_entries = dmenu_entries
        self.result_text = None
        self.result_code = 1 if opts.mode == "dmenu" else 0
        self.selected_index = 0
        self._loading = False
        self._initial_select_pending = True
        self._auto_select_scheduled = False
        self._entries_loaded = False
        try:
            self.show_launcher()
        except Exception as exc:  # noqa: BLE001 - report to the socket client
            self._active_response = None
            try:
                self._hide_service_window()
            except Exception:  # noqa: BLE001 - best effort cleanup
                pass
            respond(
                {
                    "type": "final",
                    "code": 1,
                    "stdout": "",
                    "stderr": f"peel-launcher: {exc}\n",
                    "service_error": True,
                    "fallback": True,
                }
            )

    def _refresh_warm_index(self, *, force: bool = False) -> None:
        if not self.service_mode:
            return
        if not force and not self._index_dirty and self._base_entries is not None:
            return
        from . import apps

        self._base_entries = apps.load_entries()
        self._action_entries = None
        self._path_entries = apps.load_path_executables()
        self._path_names_cache = {
            entry.name for entry in self._path_entries or []
        }
        self._index_dirty = False
        self._install_index_monitors()

    def _install_index_monitors(self) -> None:
        if self._index_monitors:
            return
        from . import apps

        directories: list[Path] = []
        for root in apps.xdg_app_dirs():
            if not root.is_dir():
                continue
            directories.append(root)
            try:
                for child in root.rglob("*"):
                    if child.is_dir():
                        directories.append(child)
            except OSError:
                continue
        directories.extend(
            directory for directory in apps.path_directories() if directory.is_dir()
        )
        seen: set[str] = set()
        for directory in directories:
            key = str(directory)
            if key in seen:
                continue
            seen.add(key)
            try:
                monitor = Gio.File.new_for_path(key).monitor_directory(
                    Gio.FileMonitorFlags.NONE, None
                )
            except Exception:  # noqa: BLE001 - monitoring is best effort
                continue
            monitor.connect("changed", self._on_index_changed)
            self._index_monitors.append(monitor)

    def _on_index_changed(self, *_args) -> None:
        self._index_dirty = True

    def _complete_active(self, code: int, stdout: str = "", stderr: str = "") -> None:
        respond = self._active_response
        self._active_response = None
        if respond is None:
            return
        respond(
            {
                "type": "final",
                "code": int(code),
                "stdout": stdout,
                "stderr": stderr,
            }
        )

    def _monitor_and_size(self) -> tuple[object | None, int, int]:
        display = Gdk.Display.get_default()
        if display is None:
            return None, 1920, 1080
        model = display.get_monitors()
        monitors = [model.get_item(i) for i in range(model.get_n_items())]
        if not monitors:
            return None, 1920, 1080
        wanted = self.options.output or cursor_monitor_name()
        chosen = None
        if wanted:
            chosen = next(
                (monitor for monitor in monitors if _connector(monitor) == wanted),
                None,
            )
        if chosen is None:
            try:
                chosen = display.get_primary_monitor()
            except Exception:  # noqa: BLE001
                chosen = None
        if chosen is None:
            chosen = monitors[0]
        try:
            geometry = chosen.get_geometry()
            width, height = int(geometry.width), int(geometry.height)
        except Exception:  # noqa: BLE001
            width, height = 1920, 1080
        return chosen, max(1, width), max(1, height)

    def _clear_result_rows(self) -> None:
        if self.listbox is not None:
            self._row_build_guard = True
            try:
                for row in list(self.rows):
                    self.listbox.remove(row)
            finally:
                self._row_build_guard = False
        self.rows = []
        self._result_generation += 1

    def _hide_service_window(self) -> None:
        if self._load_source_id is not None:
            GLib.source_remove(self._load_source_id)
            self._load_source_id = None
        self._clear_result_rows()
        self.results = []
        self._entries_loaded = False
        self._auto_select_scheduled = False
        if self.entry is not None:
            try:
                self.entry.set_text("")
            except Exception:  # noqa: BLE001 - window may be shutting down
                pass
        window = self.window
        if window is not None:
            try:
                window.set_visible(False)
            except Exception:  # noqa: BLE001
                pass

def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        cli = launcher_options.parse_args(args)
    except UsageError as exc:
        print(str(exc).removeprefix("error: "), file=sys.stderr)
        return 1
    if cli.show_help:
        sys.stdout.write(launcher_options.help_text())
        return 0
    if cli.show_version:
        from . import __version__

        print(f"peel-launcher {__version__}")
        return 0
    if cli.check_config:
        if cli.config_path:
            error = launcher_options.check_config_file(cli.config_path)
        else:
            default_path = Path(
                os.environ.get("PEEL_LAUNCHER_CONFIG", str(DEFAULT_CONFIG))
            )
            error = launcher_options.check_config_file(
                default_path, missing_ok=True
            )
        if error is None:
            config, _style, _ok = load_launcher_config()
            try:
                launcher_options.resolve_launcher_options(config, cli)
            except UsageError as exc:
                error = str(exc).removeprefix("error: ")
        if error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        return 0

    config, style_path, _ok = load_launcher_config()
    try:
        config, opts = launcher_options.resolve_launcher_options(config, cli)
    except UsageError as exc:
        print(str(exc).removeprefix("error: "), file=sys.stderr)
        return 1

    dmenu_entries: list = []
    if opts.mode == "dmenu" and not opts.prompt_only:
        from . import dmenu

        try:
            data = sys.stdin.buffer.read()
        except AttributeError:
            data = sys.stdin.read()
        if opts.no_run_if_empty and not data:
            return 1
        dmenu_entries = dmenu.entries_from_options(data, opts)
        if opts.no_run_if_empty and not dmenu_entries:
            return 1

    display = Gdk.Display.get_default()
    if display is None:
        print("peel-launcher: no Wayland display", file=sys.stderr)
        return 1
    app = LauncherApplication(config, style_path, opts, dmenu_entries)
    code = app.run([sys.argv[0]])
    if opts.mode == "dmenu":
        if app.result_text is None:
            return app.result_code or 1
        sys.stdout.write(app.result_text + "\n")
        sys.stdout.flush()
        return 0
    return code


if __name__ == "__main__":
    raise SystemExit(main())
