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

APP_ID = "dev.ahmed.PeelLauncher"
DEFAULT_CONFIG = Path.home() / ".config" / "peel-launcher" / "config.json"
DEFAULT_STYLE = Path.home() / ".config" / "peel-launcher" / "style.css"
DEFAULT_LAUNCHER = {
    "backend": "fuzzel",
    "width": 560,
    "lines": 12,
    "font": "FiraCode Nerd Font:size=11",
    "icon_theme": "Papirus",
    "icon_size": 30,
    "icon_position": "left",
    "border_width": 2,
    "border_radius": 16,
    "opacity": 0.96,
    "anchor": "top",
    "x_margin": 16,
    "y_margin": 180,
    "monitor_positions": {},
}
FALLBACK_CSS = """
window.peel-launcher-window { background-color: transparent; }
.peel-launcher-panel {
  background-color: rgba(22, 25, 37, 0.96);
  color: #B8B6B4;
  border: 2px solid rgba(197, 14, 210, 0.85);
  border-radius: 16px;
  padding: 12px;
}
entry.peel-launcher-entry {
  background: transparent; border: none; box-shadow: none; color: #B8B6B4;
}
.peel-launcher-prompt { color: #c50ed2; font-weight: 700; }
.peel-launcher-separator { background-color: rgba(184,182,180,0.1); min-height: 1px; margin: 8px 0; }
list.peel-launcher-list { background: transparent; }
row.peel-launcher-row { padding: 6px 8px; border-radius: 8px; }
row.peel-launcher-row:selected { background-color: rgba(197,14,210,0.24); }
.peel-launcher-name { font-weight: 600; }
.peel-launcher-comment { color: #6d707b; font-size: 0.85em; }
.peel-launcher-empty { color: #6d707b; padding: 16px 8px; }
.peel-launcher-footer { color: #6d707b; font-size: 0.8em; padding: 8px 4px 0 4px; }
"""
ROW_HEIGHT = 50
DMENU_ROW_HEIGHT = 33
RESULT_BATCH_SIZE = 20
# Space kept for the search entry, separator, footer, panel padding and
# border. The result list is capped against the monitor's logical height so
# fractional scaling or high `lines` values cannot push the panel off-screen.
PANEL_CHROME_ALLOWANCE = 96
PANEL_BOTTOM_MARGIN = 16


def _css_escape(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def configure_password_entry(entry, password: bool) -> None:
    """Toggle hidden password entry state without leaking typed text."""
    entry.set_visibility(not password)
    entry.set_input_purpose(
        Gtk.InputPurpose.PASSWORD if password else Gtk.InputPurpose.FREE_FORM
    )


def font_override_css(font: str) -> str:
    """Build high-priority CSS for fuzzel-style fontconfig font strings."""
    raw = str(font or "").strip()
    if not raw:
        return ""
    families: list[str] = []
    size_declaration = ""
    for spec in raw.split(","):
        part = spec.strip()
        if not part:
            continue
        family, separator, attrs = part.partition(":")
        name = family.strip().strip("\"'")
        if name:
            families.append(name)
        if separator and not size_declaration:
            pixel = re.search(r"(?<![\w-])pixel-size=([0-9.]+)", attrs)
            points = re.search(r"(?<![\w-])size=([0-9.]+)", attrs)
            if pixel:
                size_declaration = f"font-size: {pixel.group(1)}px;"
            elif points:
                size_declaration = f"font-size: {points.group(1)}pt;"
    if not families:
        return ""
    family_css = ", ".join(f'"{_css_escape(name)}"' for name in families)
    declarations = [f"font-family: {family_css}, monospace;"]
    if size_declaration:
        declarations.append(size_declaration)
    selectors = (
        "entry.peel-launcher-entry, .peel-launcher-prompt, "
        ".peel-launcher-name, .peel-launcher-panel"
    )
    return f"{selectors} {{ {' '.join(declarations)} }}\n"


_ANCHOR_ALIGN = {
    "top-left": (Gtk.Align.START, Gtk.Align.START),
    "top": (Gtk.Align.CENTER, Gtk.Align.START),
    "top-right": (Gtk.Align.END, Gtk.Align.START),
    "left": (Gtk.Align.START, Gtk.Align.CENTER),
    "center": (Gtk.Align.CENTER, Gtk.Align.CENTER),
    "right": (Gtk.Align.END, Gtk.Align.CENTER),
    "bottom-left": (Gtk.Align.START, Gtk.Align.END),
    "bottom": (Gtk.Align.CENTER, Gtk.Align.END),
    "bottom-right": (Gtk.Align.END, Gtk.Align.END),
}


def load_launcher_config(path: Path | None = None) -> tuple[dict, Path, bool]:
    path = path or Path(
        os.environ.get("PEEL_LAUNCHER_CONFIG", str(DEFAULT_CONFIG))
    )
    loaded = dict(DEFAULT_LAUNCHER)
    ok = False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            loaded.update(raw)
            ok = True
    except (OSError, json.JSONDecodeError):
        pass
    style = path.with_name("style.css")
    style_env = os.environ.get("PEEL_LAUNCHER_STYLE", "")
    if style_env:
        style = Path(style_env)
    return loaded, style, ok


def _connector(monitor) -> str:
    getter = getattr(monitor, "get_connector", None)
    if getter is None:
        return ""
    try:
        return getter() or ""
    except Exception:  # noqa: BLE001 - optional across GDK versions
        return ""


def _mmsg_socket_cursor_monitor() -> str | None:
    """Query Mango's IPC socket directly for the cursor monitor.

    Spawning ``mmsg`` takes several milliseconds (and tens of milliseconds if
    the launcher's gtk4-layer-shell LD_PRELOAD leaks into it), while the
    socket query itself takes microseconds.
    """
    path = os.environ.get("MANGO_INSTANCE_SIGNATURE", "").strip()
    if not path:
        return None
    try:
        import socket

        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            sock.connect(path)
            sock.sendall(b"get cursorpos\n")
            chunks: list[bytes] = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
                if b"\n" in chunk:
                    break
        line = b"".join(chunks).split(b"\n", 1)[0]
        payload = json.loads(line.decode("utf-8", errors="replace"))
        if isinstance(payload, dict):
            return str(payload.get("monitor") or "") or None
    except Exception:  # noqa: BLE001 - compositor IPC is optional
        return None
    return None


def cursor_monitor_name() -> str | None:
    monitor = _mmsg_socket_cursor_monitor()
    if monitor is not None:
        return monitor
    try:
        import subprocess

        from . import apps

        result = subprocess.run(
            ["mmsg", "get", "cursorpos"],
            capture_output=True,
            text=True,
            timeout=0.3,
            env=apps.launch_environment(),
        )
        payload = json.loads(result.stdout or "{}")
        return str(payload.get("monitor") or "") or None
    except Exception:  # noqa: BLE001 - mmsg is optional
        return None


class LauncherApplication(Gio.Application):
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

    def show_launcher(self) -> None:
        if not Gtk4LayerShell.is_supported():
            print("peel-launcher: layer shell is not supported", file=sys.stderr)
            self.quit()
            return
        if self.window is not None and not self.service_mode:
            self.window.destroy()
            self.window = None
        self._entries_loaded = False
        self._clear_result_rows()
        self.results = []
        self.selected_index = 0
        if self._load_source_id is not None:
            GLib.source_remove(self._load_source_id)
            self._load_source_id = None
        monitor, monitor_w, monitor_h = self._monitor_and_size()
        if self.window is None:
            self._create_window()
        self._configure_window(
            monitor, monitor_w, monitor_h, _connector(monitor)
        )
        assert self.window is not None
        self.window.present()
        if self.entry is not None:
            self.entry.grab_focus()
        # Let GTK paint the prompt first, matching fuzzel's perceived startup:
        # the window appears immediately and rows populate on the next idle.
        self._load_source_id = GLib.idle_add(self._begin_load_entries)

    def _placement_for(self, monitor_name: str) -> dict:
        """Return configured placement, including a per-monitor override."""
        return resolve_placement(self.config, monitor_name)

    def _layout_margins(
        self, monitor_h: int, monitor_name: str = ""
    ) -> tuple[Gtk.Align, Gtk.Align, int, int, int, int]:
        if self.options.layout_explicit:
            anchor = self.options.anchor or "center"
            x_margin = max(0, int(self.options.x_margin))
            y_margin = max(0, int(self.options.y_margin))
        else:
            placement = self._placement_for(monitor_name)
            anchor = placement["anchor"]
            x_margin = placement["x_margin"]
            y_margin = placement["y_margin"]
        halign, valign = _ANCHOR_ALIGN[anchor]
        margin_start, margin_end, margin_top, margin_bottom = (
            placement_margins(
                {
                    "anchor": anchor,
                    "x_margin": x_margin,
                    "y_margin": y_margin,
                }
            )
        )
        return (
            halign,
            valign,
            margin_start,
            margin_end,
            margin_top,
            margin_bottom,
        )

    def _create_window(self) -> None:
        window = Gtk.Window()
        window.set_decorated(False)
        window.set_resizable(False)
        window.add_css_class("peel-launcher-window")
        Gtk4LayerShell.init_for_window(window)
        Gtk4LayerShell.set_exclusive_zone(window, 0)
        Gtk4LayerShell.set_keyboard_mode(
            window, Gtk4LayerShell.KeyboardMode.EXCLUSIVE
        )
        for edge in (
            Gtk4LayerShell.Edge.LEFT,
            Gtk4LayerShell.Edge.RIGHT,
            Gtk4LayerShell.Edge.TOP,
            Gtk4LayerShell.Edge.BOTTOM,
        ):
            Gtk4LayerShell.set_anchor(window, edge, True)
            Gtk4LayerShell.set_margin(window, edge, 0)

        overlay = Gtk.Overlay()
        overlay.set_hexpand(True)
        overlay.set_vexpand(True)
        background = Gtk.Box()
        background.set_hexpand(True)
        background.set_vexpand(True)
        bg_click = Gtk.GestureClick()
        bg_click.set_button(0)
        bg_click.connect("pressed", lambda *_args: self._cancel())
        background.add_controller(bg_click)
        overlay.set_child(background)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        panel.add_css_class("peel-launcher-panel")
        self.panel = panel

        search_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8
        )
        prompt = Gtk.Label()
        prompt.add_css_class("peel-launcher-prompt")
        prompt.set_valign(Gtk.Align.CENTER)
        self.prompt_label = prompt
        entry = Gtk.Entry()
        entry.add_css_class("peel-launcher-entry")
        entry.set_hexpand(True)
        entry.set_has_frame(False)
        entry.connect("changed", lambda *_: self._refresh_results())
        entry.connect("activate", lambda *_: self._launch_selected())
        self.entry = entry
        search_row.append(prompt)
        search_row.append(entry)
        panel.append(search_row)
        self.search_row = search_row

        separator = Gtk.Box()
        separator.add_css_class("peel-launcher-separator")
        self.separator = separator
        panel.append(separator)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_overlay_scrolling(False)
        scroller.set_hexpand(True)
        scroller.add_css_class("peel-launcher-scroll")
        scroller.get_vadjustment().connect(
            "value-changed", self._on_scroll_changed
        )
        listbox = Gtk.ListBox()
        listbox.add_css_class("peel-launcher-list")
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listbox.set_activate_on_single_click(True)
        listbox.connect("row-activated", self._on_row_activated)
        scroller.set_child(listbox)
        panel.append(scroller)
        self.scroller = scroller
        self.listbox = listbox

        empty_label = Gtk.Label(label="No applications found")
        empty_label.add_css_class("peel-launcher-empty")
        empty_label.set_visible(False)
        panel.append(empty_label)
        self.empty_label = empty_label

        footer = Gtk.Label()
        footer.add_css_class("peel-launcher-footer")
        footer.set_xalign(0.0)
        self.footer_label = footer
        panel.append(footer)

        overlay.add_overlay(panel)

        key = Gtk.EventControllerKey()
        key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key.connect("key-pressed", self._on_key_pressed)
        window.add_controller(key)
        window.connect("map", self._on_window_mapped)
        window.connect("close-request", self._on_close_request)

        window.set_child(overlay)
        self.window = window

    def _on_close_request(self, *_args) -> bool:
        if self.window is not None and (
            self.service_mode or self.window.get_visible()
        ):
            self._cancel()
            return True
        return False

    def _configure_window(
        self, monitor, monitor_w: int, monitor_h: int, monitor_name: str = ""
    ) -> None:
        window = self.window
        panel = self.panel
        prompt = self.prompt_label
        entry = self.entry
        separator = self.separator
        footer = self.footer_label
        scroller = self.scroller
        empty_label = self.empty_label
        search_row = self.search_row
        if (
            window is None
            or panel is None
            or prompt is None
            or entry is None
            or separator is None
            or footer is None
            or scroller is None
            or empty_label is None
            or search_row is None
        ):
            return
        window.set_default_size(max(1, monitor_w), max(1, monitor_h))
        try:
            Gtk4LayerShell.set_namespace(
                window, self.options.namespace or "peel-launcher"
            )
        except Exception:  # noqa: BLE001 - namespace is fixed after realize on some builds
            pass
        layer = (
            Gtk4LayerShell.Layer.TOP
            if self.options.layer == "top"
            else Gtk4LayerShell.Layer.OVERLAY
        )
        try:
            Gtk4LayerShell.set_layer(window, layer)
        except Exception:  # noqa: BLE001
            pass
        if monitor is not None:
            try:
                Gtk4LayerShell.set_monitor(window, monitor)
            except Exception:  # noqa: BLE001
                pass

        width = max(300, min(int(self.config.get("width", 560)), monitor_w - 32))
        halign, valign, margin_start, margin_end, margin_top, margin_bottom = (
            self._layout_margins(monitor_h, monitor_name)
        )
        panel.set_size_request(width, -1)
        panel.set_halign(halign)
        panel.set_valign(valign)
        panel.set_margin_top(margin_top)
        panel.set_margin_bottom(margin_bottom)
        panel.set_margin_start(margin_start)
        panel.set_margin_end(margin_end)

        try:
            configured_lines = max(0, int(self.config.get("lines", 12)))
        except (TypeError, ValueError):
            configured_lines = 12
        self._configured_lines = configured_lines
        self._visible_lines = configured_lines
        self._vertical_available = max(
            1,
            monitor_h
            - margin_top
            - margin_bottom
            - PANEL_BOTTOM_MARGIN,
        )

        prompt.set_label(launcher_options.initial_prompt(self.options))
        prompt.set_visible(not self.options.hide_prompt)
        entry.set_placeholder_text(
            launcher_options.initial_placeholder(self.options)
        )
        entry.set_text(self.options.search or "")
        configure_password_entry(entry, self.options.password)

        list_enabled = configured_lines > 0
        separator.set_visible(list_enabled)
        footer.set_label(
            "Enter select  ·  ↑↓ navigate  ·  Esc cancel"
            if self.options.mode == "dmenu"
            else "Enter launch  ·  ↑↓ select  ·  Esc close"
        )
        footer.set_visible(list_enabled)
        empty_label.set_visible(False)
        scroller.set_visible(list_enabled)

        row_estimate = self._row_height_estimate()
        chrome_height = 0
        measured_chrome = False
        for child in (search_row, separator, footer):
            if not child.get_visible():
                continue
            _minimum, natural, _minimum_base, _natural_base = child.measure(
                Gtk.Orientation.VERTICAL, width
            )
            if natural > 0:
                measured_chrome = True
                chrome_height += int(natural)
        if not measured_chrome:
            chrome_height = PANEL_CHROME_ALLOWANCE
        if configured_lines <= 0:
            list_height = 0
        else:
            available = max(
                row_estimate, self._vertical_available - chrome_height
            )
            visible_lines = max(
                1, min(configured_lines, int(available // row_estimate))
            )
            self._visible_lines = visible_lines
            list_height = visible_lines * row_estimate
        scroller.set_min_content_height(-1)
        scroller.set_max_content_height(max(1, int(list_height)))
        if configured_lines > 0 and list_height > 0:
            # Reserve the fitted list area during the first frame so the
            # window opens at its final size before rows are populated.
            scroller.set_min_content_height(max(1, int(list_height)))
        scroller.get_vadjustment().set_value(0.0)

    def _on_window_mapped(self, *_args) -> None:
        # Fit synchronously on map so the first painted frame uses the real
        # panel chrome height, then keep an idle pass for late style updates.
        self._fit_list_height()
        GLib.idle_add(self._fit_list_height)

    def _icon_size(self) -> int:
        try:
            value = int(self.config.get("icon_size", 30))
        except (TypeError, ValueError):
            value = 30
        return max(16, min(64, value))

    def _icon_position(self) -> str:
        value = str(self.config.get("icon_position") or "left").strip().lower()
        return value if value in ("left", "right", "hidden") else "left"

    def _row_height_estimate(self) -> int:
        if self.options.mode == "dmenu":
            has_icons = any(
                bool(getattr(entry, "icon", ""))
                for entry in self.dmenu_entries
            )
            if (
                not has_icons
                or self._icon_position() == "hidden"
                or self.options.no_icons
            ):
                return DMENU_ROW_HEIGHT
            return max(DMENU_ROW_HEIGHT, self._icon_size() + 14)
        if self._icon_position() == "hidden" or self.options.no_icons:
            return ROW_HEIGHT
        return max(ROW_HEIGHT, self._icon_size() + 14)

    def _fit_list_height(self) -> bool:
        """Size the result list from the real row/chrome heights on this output.

        ``lines`` is an upper bound. The list may occupy only the logical
        monitor height left over after the launcher header/footer and safe
        margins, so fractional scaling cannot push the panel off-screen.
        """
        panel = self.panel
        scroller = self.scroller
        listbox = self.listbox
        if panel is None or scroller is None or listbox is None:
            return False
        if self._configured_lines <= 0:
            return False
        if not panel.get_mapped() or panel.get_height() <= 0:
            return False

        row_step = 0.0
        if self.rows:
            # Rows can differ by whether they have a subtitle, so size the
            # list for the tallest currently loaded row. Using the first two
            # rows could underestimate the height and cause spurious jumps
            # when a later row has a comment/description.
            for row in self.rows:
                _min_height, natural, _min_base, _nat_base = (
                    row.measure(Gtk.Orientation.VERTICAL, -1)
                )
                if natural > row_step:
                    row_step = float(natural)
            if row_step <= 0:
                _ok, bounds = self.rows[0].compute_bounds(listbox)
                if bounds.size.height > 0:
                    row_step = float(bounds.size.height)
        if row_step <= 0:
            row_step = float(self._row_height_estimate())

        chrome = max(0.0, float(panel.get_height() - scroller.get_height()))
        available = max(
            row_step,
            self._vertical_available - chrome,
        )
        visible_lines = max(
            1, min(self._configured_lines, int(available // row_step))
        )
        self._visible_lines = visible_lines
        limit = max(1, int(round(visible_lines * row_step)))
        if scroller.get_max_content_height() != limit:
            scroller.set_max_content_height(limit)
        if not self._entries_loaded:
            # Keep the reserved height in sync with the fitted height so the
            # panel does not jump when rows arrive.
            scroller.set_min_content_height(limit)
        return False

    def _begin_load_entries(self) -> bool:
        self._load_source_id = None
        self._load_entries()
        return False

    def _load_entries(self) -> None:
        if self.window is None or self.entry is None:
            return
        from . import apps, frecency

        self.history_path = Path(
            os.environ.get("PEEL_LAUNCHER_HISTORY")
            or str(frecency.default_history_path())
        )
        self.history = frecency.load_history(self.history_path)
        if self.options.mode == "dmenu":
            self._entries = []
            self._path_names = set()
        elif self.service_mode:
            self._refresh_warm_index()
            base_entries = self._base_entries or []
            if self.options.show_actions:
                if self._action_entries is None:
                    self._action_entries = apps.expand_desktop_actions(
                        base_entries
                    )
                self._entries = list(self._action_entries)
            else:
                self._entries = list(base_entries)
            if self.options.list_executables:
                self._entries.extend(self._path_entries or [])
                self._path_names = set(self._path_names_cache)
            else:
                self._path_names = set()
        else:
            self._entries = apps.load_entries()
            if self.options.show_actions:
                self._entries = apps.expand_desktop_actions(self._entries)
            if self.options.list_executables:
                path_entries = apps.load_path_executables()
                self._entries.extend(path_entries)
                self._path_names = {entry.name for entry in path_entries}
            else:
                self._path_names = set()
        self._initial_select_pending = True
        self._auto_select_scheduled = False
        self._entries_loaded = True
        self._refresh_results()

    def _on_key_pressed(self, _controller, keyval, _keycode, state) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if keyval == Gdk.KEY_Escape:
            self._cancel()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.options.mode == "dmenu" and shift:
                self._execute_dmenu_input()
            else:
                self._launch_selected()
            return True
        if keyval == Gdk.KEY_Down or (ctrl and keyval in (Gdk.KEY_n, Gdk.KEY_j)):
            self._move_selection(1)
            return True
        if keyval == Gdk.KEY_Up or (ctrl and keyval in (Gdk.KEY_p, Gdk.KEY_k)):
            self._move_selection(-1)
            return True
        if keyval == Gdk.KEY_Page_Down:
            step = max(1, getattr(self, "_visible_lines", 1) - 1)
            self._move_selection(step)
            return True
        if keyval == Gdk.KEY_Page_Up:
            step = max(1, getattr(self, "_visible_lines", 1) - 1)
            self._move_selection(-step)
            return True
        return False

    def _resolve_initial_index(self) -> int:
        if not self.results:
            return 0
        if self.options.select_index is not None:
            if self.options.mode == "dmenu":
                for index, item in enumerate(self.results):
                    if getattr(item, "index", None) == self.options.select_index:
                        return index
                return 0
            if 0 <= self.options.select_index < len(self.results):
                return self.options.select_index
            return 0
        if self.options.select is not None:
            from . import dmenu

            needle = self.options.select.strip().lower()
            if needle:
                for index, item in enumerate(self.results):
                    if isinstance(item, dmenu.DmenuEntry):
                        haystacks = (
                            item.display,
                            item.raw,
                            item.match_text,
                        )
                    else:
                        haystacks = (
                            item.name,
                            item.comment,
                            item.generic,
                            item.desktop_id,
                        )
                    if any(needle in text.lower() for text in haystacks):
                        return index
        return 0

    def _refresh_results(self) -> None:
        if (
            self.listbox is None
            or self.entry is None
            or self._loading
            or not self._entries_loaded
        ):
            return
        from . import apps, dmenu

        raw_text = self.entry.get_text()
        query = raw_text.strip()
        if self.options.mode == "dmenu":
            initial_count = len(self.dmenu_entries)
            self.results = dmenu.rank_entries(self.dmenu_entries, query)[:200]
        else:
            entries = getattr(self, "_entries", [])
            if not query:
                # Settings pages are search-only: keep them out of the initial
                # all-applications list, like a desktop search provider.
                entries = [
                    entry for entry in entries if not entry.search_only
                ]
            initial_count = len(entries)
            ranked = apps.rank_entries(
                entries,
                query,
                self.history,
                now=time.time(),
                fields=self.options.match_fields,
            )
            self.results = list(ranked[:200])
            # A single typed token already matches the indexed PATH entry;
            # only run `command arg...` or explicit paths through the runner.
            shares_runner = (
                " " in raw_text
                or "\t" in raw_text
                or "/" in query
                or query.startswith("~")
            )
            if self.options.list_executables and query and shares_runner:
                run_entry = apps.run_command_entry(raw_text)
                if run_entry is not None:
                    in_path = (
                        len(run_entry.command) == 1
                        and run_entry.exec in self._path_names
                    )
                    if not in_path:
                        self.results = [run_entry, *self.results][:200]
        self._result_generation += 1
        self._load_more_scheduled = False
        self._row_build_guard = True
        try:
            for row in list(self.rows):
                self.listbox.remove(row)
            self.rows = []
        finally:
            self._row_build_guard = False
        if self._configured_lines > 0:
            initial_batch = max(
                1, min(RESULT_BATCH_SIZE, self._configured_lines + 2)
            )
        else:
            initial_batch = 1
        self._append_result_rows(initial_batch)
        has_results = bool(self.results)
        list_enabled = self._configured_lines > 0
        if self.scroller is not None:
            self.scroller.set_min_content_height(-1)
            self.scroller.set_visible(has_results and list_enabled)
        if self.empty_label is not None:
            self.empty_label.set_visible((not has_results) and list_enabled)
            if not has_results:
                if self.options.mode == "dmenu":
                    if query and self.options.only_match:
                        message = "No matching entries"
                    elif query:
                        message = "Press Enter to use typed text"
                    else:
                        message = "No entries"
                else:
                    message = (
                        "No matching applications"
                        if query
                        else "No applications found"
                    )
                self.empty_label.set_label(message)
        if has_results:
            if self._initial_select_pending:
                index = self._resolve_initial_index()
                self._initial_select_pending = False
            else:
                index = 0
            self._select_index(index, scroll=False)
        else:
            self._initial_select_pending = False
            self.selected_index = 0
        if (
            self.options.auto_select
            and len(self.results) == 1
            and initial_count > 1
            and not self._auto_select_scheduled
        ):
            self._auto_select_scheduled = True
            GLib.idle_add(self._auto_select_if_ready)
        GLib.idle_add(self._fit_list_height)

    def _auto_select_if_ready(self) -> bool:
        if (
            self.window is not None
            and len(self.results) == 1
            and self.entry is not None
        ):
            self._launch_index(0)
        else:
            self._auto_select_scheduled = False
        return False

    def _append_result_rows(self, limit: int) -> None:
        if self.listbox is None:
            return
        target = min(len(self.results), max(0, int(limit)))
        if target <= len(self.rows):
            return
        self._row_build_guard = True
        try:
            for index in range(len(self.rows), target):
                row = self._build_row(self.results[index], index)
                self.rows.append(row)
                self.listbox.append(row)
        finally:
            self._row_build_guard = False

    def _append_more_results(self, generation: int) -> bool:
        if generation != self._result_generation:
            return False
        self._load_more_scheduled = False
        if len(self.rows) >= len(self.results):
            return False
        self._append_result_rows(len(self.rows) + RESULT_BATCH_SIZE)
        if self.scroller is not None and len(self.rows) < len(self.results):
            adjustment = self.scroller.get_vadjustment()
            threshold = max(
                ROW_HEIGHT,
                float(adjustment.get_page_size()) * 0.5,
            )
            if (
                adjustment.get_value() + adjustment.get_page_size()
                >= adjustment.get_upper() - threshold
            ):
                self._schedule_more_results()
        return False

    def _schedule_more_results(self) -> None:
        if (
            self._row_build_guard
            or self._load_more_scheduled
            or len(self.rows) >= len(self.results)
        ):
            return
        self._load_more_scheduled = True
        GLib.idle_add(self._append_more_results, self._result_generation)

    def _on_scroll_changed(self, adjustment) -> None:
        if self._row_build_guard or len(self.rows) >= len(self.results):
            return
        upper = float(adjustment.get_upper())
        page = float(adjustment.get_page_size())
        value = float(adjustment.get_value())
        if upper <= page:
            return
        threshold = max(ROW_HEIGHT, page * 0.5)
        if value + page >= upper - threshold:
            self._schedule_more_results()

    def _build_row(self, item, index: int) -> Gtk.ListBoxRow:
        from . import dmenu

        row = Gtk.ListBoxRow()
        row.add_css_class("peel-launcher-row")
        row.set_activatable(True)
        content = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=12
        )
        if isinstance(item, dmenu.DmenuEntry):
            title = item.display or " "
            subtitle = ""
            icon_name = item.icon
        else:
            title = item.name
            subtitle = item.comment or item.generic
            icon_name = item.icon or "application-x-executable"
        icon_position = self._icon_position()
        icon_widget = None
        if (
            not self.options.no_icons
            and icon_position != "hidden"
            and icon_name
        ):
            resolved = self._resolve_icon(icon_name)
            if resolved is not None:
                icon_widget = Gtk.Image()
                icon_widget.set_pixel_size(self._icon_size())
                icon_widget.add_css_class("peel-launcher-icon")
                icon_widget.set_from_file(resolved)
                if icon_position == "left":
                    content.append(icon_widget)
        labels = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=1,
            valign=Gtk.Align.CENTER,
        )
        labels.set_hexpand(True)
        name = Gtk.Label(label=title)
        name.add_css_class("peel-launcher-name")
        name.set_xalign(0.0)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        labels.append(name)
        if subtitle:
            comment = Gtk.Label(label=subtitle)
            comment.add_css_class("peel-launcher-comment")
            comment.set_xalign(0.0)
            comment.set_ellipsize(Pango.EllipsizeMode.END)
            labels.append(comment)
        content.append(labels)
        if icon_widget is not None and icon_position == "right":
            content.append(icon_widget)
        row.set_child(content)
        motion = Gtk.EventControllerMotion()
        motion.connect(
            "motion", lambda *_args, i=index: self._select_index(i, scroll=False)
        )
        row.add_controller(motion)
        return row

    def _resolve_icon(self, icon_name: str) -> str | None:
        if icon_name in self._icon_cache:
            return self._icon_cache[icon_name]
        if self._icon_resolver is None:
            from .icons import IconResolver

            self._icon_resolver = IconResolver(
                theme=str(self.config.get("icon_theme") or ""),
                size=self._icon_size(),
            )
        resolved: str | None = None
        for raw in str(icon_name).split(","):
            candidate = raw.strip()
            if not candidate:
                continue
            path = Path(candidate).expanduser()
            try:
                if path.is_file():
                    resolved = str(path)
                    break
            except OSError:
                pass
            if candidate.startswith(("/", "~")):
                continue
            resolved = self._icon_resolver.resolve(candidate)
            if resolved is not None:
                break
        self._icon_cache[icon_name] = resolved
        return resolved

    def _on_row_activated(self, _listbox, row) -> None:
        if self._row_build_guard:
            return
        try:
            index = self.rows.index(row)
        except ValueError:
            return
        self._launch_index(index)

    def _select_index(self, index: int, *, scroll: bool = True) -> None:
        if not self.results or self.listbox is None:
            return
        index = max(0, min(index, len(self.results) - 1))
        if index >= len(self.rows):
            self._append_result_rows(index + 1)
        if index >= len(self.rows):
            return
        self.selected_index = index
        row = self.rows[index]
        if self.listbox.get_selected_row() is not row:
            self._row_build_guard = True
            try:
                self.listbox.select_row(row)
            finally:
                self._row_build_guard = False
        if scroll:
            GLib.idle_add(self._scroll_to_selected)

    def _scroll_to_selected(self) -> bool:
        if (
            not self.rows
            or self.scroller is None
            or self.listbox is None
            or self.selected_index >= len(self.rows)
        ):
            return False
        row = self.rows[self.selected_index]
        ok, bounds = row.compute_bounds(self.listbox)
        if not ok:
            return False
        adjustment = self.scroller.get_vadjustment()
        top = float(bounds.origin.y)
        bottom = top + float(bounds.size.height)
        value = float(adjustment.get_value())
        page = float(adjustment.get_page_size())
        if top < value:
            adjustment.set_value(top)
        elif bottom > value + page:
            adjustment.set_value(max(0.0, bottom - page))
        return False

    def _move_selection(self, delta: int) -> None:
        if not self.rows:
            return
        self._select_index(self.selected_index + delta)

    def _launch_selected(self) -> None:
        if (
            self.rows
            and 0 <= self.selected_index < len(self.results)
        ):
            self._launch_index(self.selected_index)
            return
        if self.options.mode != "dmenu" or self.options.only_match:
            return
        if self.entry is None:
            return
        raw_text = self.entry.get_text()
        if not raw_text:
            return
        from . import dmenu

        self._finish_dmenu(
            dmenu.accepted_output(None, raw_text, self.options)
        )

    def _launch_index(self, index: int) -> None:
        if not (0 <= index < len(self.results)):
            return
        from . import dmenu, frecency

        item = self.results[index]
        if isinstance(item, dmenu.DmenuEntry):
            value = dmenu.accepted_output(item, "", self.options)
            self._finish_dmenu(value)
            return
        entry = item
        if self.history_path is not None and not entry.desktop_id.startswith(
            "run:"
        ):
            try:
                self.history = frecency.record_launch(
                    self.history_path, entry.desktop_id
                )
            except OSError:
                pass
        # Keep the held application alive just long enough for the timeout to
        # launch the chosen entry, then release it so the process exits (the
        # warm service keeps its hold and launches while hidden).
        launch_prefix = self.options.launch_prefix
        terminal = self.options.terminal
        self.hide_launcher(quit=False)
        GLib.timeout_add(50, self._do_launch, entry, launch_prefix, terminal)

    def _execute_dmenu_input(self) -> None:
        """Fuzzel's Shift+Enter execute-input: return the typed prompt text."""
        if self.entry is None:
            return
        from . import dmenu

        self._finish_dmenu(
            dmenu.accepted_output(None, self.entry.get_text(), self.options)
        )

    def _finish_dmenu(self, value: str) -> None:
        self.result_text = value
        self.result_code = 0
        self.hide_launcher(quit=True)

    def _do_launch(
        self,
        entry: "apps.AppEntry",
        launch_prefix: tuple[str, ...] | None = None,
        terminal: tuple[str, ...] | None = None,
    ) -> bool:
        from . import apps

        try:
            launched = apps.launch_entry(
                entry,
                action_id=entry.action_id,
                prefix=(
                    self.options.launch_prefix
                    if launch_prefix is None
                    else launch_prefix
                ),
                terminal=(
                    self.options.terminal if terminal is None else terminal
                ),
            )
            if not launched:
                print(
                    f"peel-launcher: could not launch {entry.desktop_id}",
                    file=sys.stderr,
                )
        except Exception as exc:  # noqa: BLE001 - leave a diagnostic in logs
            print(
                f"peel-launcher: could not launch {entry.desktop_id}: {exc}",
                file=sys.stderr,
            )
        if not self.service_mode and self._held:
            self._held = False
            self.release()
        return False

    def _complete_service_hide(self) -> None:
        if self._active_response is None:
            return
        if self.options.mode == "dmenu":
            if self.result_text is None:
                self._complete_active(self.result_code or 1)
            else:
                self._complete_active(
                    0, stdout=self.result_text + "\n"
                )
        else:
            self._complete_active(0)

    def _cancel(self) -> None:
        self.result_text = None
        self.result_code = 2 if self.options.mode == "dmenu" else 0
        self.hide_launcher()

    def hide_launcher(self, *, quit: bool = True) -> None:
        if self.service_mode:
            self._hide_service_window()
            if self._load_source_id is not None:
                GLib.source_remove(self._load_source_id)
                self._load_source_id = None
            self._complete_service_hide()
            self.result_text = None
            return
        window = self.window
        self.window = None
        self.panel = None
        self.search_row = None
        self.separator = None
        self.prompt_label = None
        self.entry = None
        self.footer_label = None
        self.listbox = None
        self.scroller = None
        self.empty_label = None
        self.rows = []
        self.results = []
        self._auto_select_scheduled = False
        self._entries_loaded = False
        if self._load_source_id is not None:
            GLib.source_remove(self._load_source_id)
            self._load_source_id = None
        if window is not None:
            try:
                window.hide()
                window.destroy()
            except Exception:  # noqa: BLE001 - window may already be gone
                pass
        if quit and self._held:
            self._held = False
            self.release()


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
