"""GTK4 layer-shell interface for Peel Launcher."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Gtk4LayerShell, Pango  # noqa: E402

from . import apps, frecency  # noqa: E402

APP_ID = "dev.ahmed.PeelLauncher"
DEFAULT_CONFIG = Path.home() / ".config" / "peel-launcher" / "config.json"
DEFAULT_STYLE = Path.home() / ".config" / "peel-launcher" / "style.css"
DEFAULT_LAUNCHER = {
    "backend": "fuzzel",
    "width": 560,
    "lines": 12,
    "font": "FiraCode Nerd Font:size=11",
    "icon_theme": "Papirus",
    "border_width": 2,
    "border_radius": 16,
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
ROW_HEIGHT = 54
# Space kept for the search entry, separator, footer, panel padding and
# border. The result list is capped against the monitor's logical height so
# fractional scaling or high `lines` values cannot push the panel off-screen.
PANEL_CHROME_ALLOWANCE = 150
PANEL_BOTTOM_MARGIN = 16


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


def cursor_monitor_name() -> str | None:
    try:
        result = subprocess.run(
            ["mmsg", "get", "cursorpos"],
            capture_output=True,
            text=True,
            timeout=0.3,
        )
        payload = json.loads(result.stdout or "{}")
        return str(payload.get("monitor") or "") or None
    except Exception:  # noqa: BLE001 - mmsg is optional
        return None


class LauncherApplication(Gtk.Application):
    def __init__(self, config: dict, style_path: Path):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.config = config
        self.style_path = style_path
        self.window: Gtk.Window | None = None
        self.panel: Gtk.Box | None = None
        self.entry: Gtk.Entry | None = None
        self.listbox: Gtk.ListBox | None = None
        self.scroller: Gtk.ScrolledWindow | None = None
        self.empty_label: Gtk.Label | None = None
        self.results: list[apps.AppEntry] = []
        self.rows: list[Gtk.ListBoxRow] = []
        self.history: dict = {}
        self.selected_index = 0
        self.history_path: Path | None = None
        self._monitor_h = 1080
        self._top_margin = 0
        self._configured_lines = 12
        self._held = False
        self._style_loaded = False
        self._row_build_guard = False

    def _ensure_style(self) -> None:
        if self._style_loaded:
            return
        self._style_loaded = True
        display = Gdk.Display.get_default()
        if display is None:
            return
        provider = Gtk.CssProvider()
        css = FALLBACK_CSS
        try:
            css = self.style_path.read_text(encoding="utf-8")
        except OSError:
            pass
        provider.load_from_data(css.encode("utf-8"), -1)
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        icon_theme = str(self.config.get("icon_theme") or "").strip()
        settings = Gtk.Settings.get_default()
        if icon_theme and settings is not None:
            try:
                settings.set_property("gtk-icon-theme-name", icon_theme)
            except (AttributeError, TypeError, GLib.Error):
                pass

    def do_activate(self) -> None:  # noqa: N802 - GObject vfunc
        if not self._held:
            self.hold()
            self._held = True
            self._ensure_style()
        if self.window is not None and self.window.get_visible():
            self.hide_launcher()
            return
        self.show_launcher()

    def _monitor_and_size(self) -> tuple[object | None, int, int]:
        display = Gdk.Display.get_default()
        if display is None:
            return None, 1920, 1080
        model = display.get_monitors()
        monitors = [model.get_item(i) for i in range(model.get_n_items())]
        if not monitors:
            return None, 1920, 1080
        wanted = cursor_monitor_name()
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

    def show_launcher(self) -> None:
        if not Gtk4LayerShell.is_supported():
            print("peel-launcher: layer shell is not supported", file=sys.stderr)
            self.quit()
            return
        if self.window is not None:
            self.window.destroy()
            self.window = None
        monitor, monitor_w, monitor_h = self._monitor_and_size()
        self._build_window(monitor, monitor_w, monitor_h)
        assert self.window is not None
        self.window.present()
        if self.entry is not None:
            self.entry.grab_focus()
        self._load_entries()

    def _build_window(self, monitor, monitor_w: int, monitor_h: int) -> None:
        window = Gtk.Window(application=self)
        window.set_decorated(False)
        window.set_resizable(False)
        window.set_default_size(max(1, monitor_w), max(1, monitor_h))
        window.add_css_class("peel-launcher-window")
        Gtk4LayerShell.init_for_window(window)
        Gtk4LayerShell.set_namespace(window, "peel-launcher")
        Gtk4LayerShell.set_layer(window, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_exclusive_zone(window, 0)
        Gtk4LayerShell.set_keyboard_mode(
            window, Gtk4LayerShell.KeyboardMode.EXCLUSIVE
        )
        if monitor is not None:
            try:
                Gtk4LayerShell.set_monitor(window, monitor)
            except Exception:  # noqa: BLE001
                pass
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
        bg_click.connect("pressed", lambda *_args: self.hide_launcher())
        background.add_controller(bg_click)
        overlay.set_child(background)

        width = max(300, min(int(self.config.get("width", 560)), monitor_w - 32))
        top_margin = min(180, max(36, monitor_h // 5))
        configured_lines = max(1, int(self.config.get("lines", 12)))
        self._monitor_h = monitor_h
        self._top_margin = top_margin
        self._configured_lines = configured_lines
        max_list_height = max(
            ROW_HEIGHT,
            monitor_h - top_margin - PANEL_BOTTOM_MARGIN - PANEL_CHROME_ALLOWANCE,
        )
        list_height = min(configured_lines * ROW_HEIGHT, max_list_height)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        panel.add_css_class("peel-launcher-panel")
        panel.set_size_request(width, -1)
        panel.set_halign(Gtk.Align.CENTER)
        panel.set_valign(Gtk.Align.START)
        panel.set_margin_top(top_margin)
        panel.set_margin_start(16)
        panel.set_margin_end(16)
        self.panel = panel

        search_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8
        )
        prompt = Gtk.Label(label="❯")
        prompt.add_css_class("peel-launcher-prompt")
        prompt.set_valign(Gtk.Align.CENTER)
        self.entry = Gtk.Entry()
        self.entry.add_css_class("peel-launcher-entry")
        self.entry.set_placeholder_text("Search applications")
        self.entry.set_hexpand(True)
        self.entry.set_has_frame(False)
        self.entry.connect("changed", lambda *_: self._refresh_results())
        self.entry.connect("activate", lambda *_: self._launch_selected())
        search_row.append(prompt)
        search_row.append(self.entry)
        panel.append(search_row)

        separator = Gtk.Box()
        separator.add_css_class("peel-launcher-separator")
        panel.append(separator)

        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_propagate_natural_height(True)
        self.scroller.set_max_content_height(max(1, int(list_height)))
        self.scroller.set_overlay_scrolling(False)
        self.scroller.set_hexpand(True)
        self.scroller.add_css_class("peel-launcher-scroll")
        self.listbox = Gtk.ListBox()
        self.listbox.add_css_class("peel-launcher-list")
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.set_activate_on_single_click(True)
        self.listbox.connect("row-activated", self._on_row_activated)
        self.scroller.set_child(self.listbox)
        panel.append(self.scroller)

        self.empty_label = Gtk.Label(label="No applications found")
        self.empty_label.add_css_class("peel-launcher-empty")
        self.empty_label.set_visible(False)
        panel.append(self.empty_label)

        footer = Gtk.Label(label="Enter launch  ·  ↑↓ select  ·  Esc close")
        footer.add_css_class("peel-launcher-footer")
        footer.set_xalign(0.0)
        panel.append(footer)

        overlay.add_overlay(panel)

        key = Gtk.EventControllerKey()
        key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key.connect("key-pressed", self._on_key_pressed)
        window.add_controller(key)
        window.connect("map", self._on_window_mapped)

        window.set_child(overlay)
        self.window = window

    def _on_window_mapped(self, *_args) -> None:
        GLib.idle_add(self._fit_list_height)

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
        if not panel.get_mapped() or panel.get_height() <= 0:
            return False

        row_step = 0.0
        if self.rows:
            if len(self.rows) >= 2:
                ok_first, first = self.rows[0].compute_bounds(listbox)
                ok_second, second = self.rows[1].compute_bounds(listbox)
                if ok_first and ok_second and second.origin.y > first.origin.y:
                    row_step = float(second.origin.y - first.origin.y)
            if row_step <= 0:
                _ok, bounds = self.rows[0].compute_bounds(listbox)
                if bounds.size.height > 0:
                    row_step = float(bounds.size.height)
            if row_step <= 0:
                _min_height, natural, _min_base, _nat_base = (
                    self.rows[0].measure(Gtk.Orientation.VERTICAL, -1)
                )
                row_step = float(max(1, natural))
        if row_step <= 0:
            row_step = float(ROW_HEIGHT)

        chrome = max(0.0, float(panel.get_height() - scroller.get_height()))
        available = max(
            row_step,
            self._monitor_h
            - self._top_margin
            - PANEL_BOTTOM_MARGIN
            - chrome,
        )
        visible_lines = max(
            1, min(self._configured_lines, int(available // row_step))
        )
        limit = max(1, int(round(visible_lines * row_step)))
        if scroller.get_max_content_height() != limit:
            scroller.set_max_content_height(limit)
        return False

    def _load_entries(self) -> None:
        self.history_path = Path(
            os.environ.get("PEEL_LAUNCHER_HISTORY")
            or str(frecency.default_history_path())
        )
        self.history = frecency.load_history(self.history_path)
        self._entries = apps.load_entries()
        if self.entry is not None:
            self.entry.set_text("")
        self._refresh_results()

    def _on_key_pressed(self, _controller, keyval, _keycode, state) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if keyval == Gdk.KEY_Escape:
            self.hide_launcher()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._launch_selected()
            return True
        if keyval == Gdk.KEY_Down or (ctrl and keyval in (Gdk.KEY_n, Gdk.KEY_j)):
            self._move_selection(1)
            return True
        if keyval == Gdk.KEY_Up or (ctrl and keyval in (Gdk.KEY_p, Gdk.KEY_k)):
            self._move_selection(-1)
            return True
        if keyval == Gdk.KEY_Page_Down:
            self._move_selection(max(1, int(self.config.get("lines", 12)) - 1))
            return True
        if keyval == Gdk.KEY_Page_Up:
            self._move_selection(-max(1, int(self.config.get("lines", 12)) - 1))
            return True
        return False

    def _refresh_results(self) -> None:
        if self.listbox is None or self.entry is None:
            return
        query = self.entry.get_text().strip()
        entries = getattr(self, "_entries", [])
        self.results = apps.rank_entries(
            entries, query, self.history, now=time.time()
        )[:200]
        self._row_build_guard = True
        try:
            for row in list(self.rows):
                self.listbox.remove(row)
            self.rows = []
            for index, entry in enumerate(self.results):
                row = self._build_row(entry, index)
                self.rows.append(row)
                self.listbox.append(row)
        finally:
            self._row_build_guard = False
        has_results = bool(self.results)
        if self.scroller is not None:
            self.scroller.set_visible(has_results)
        if self.empty_label is not None:
            self.empty_label.set_visible(not has_results)
            if has_results:
                self.empty_label.set_label("No matching applications")
            else:
                self.empty_label.set_label(
                    "No matching applications" if query else "No applications found"
                )
        if has_results:
            self._select_index(0, scroll=False)
        else:
            self.selected_index = 0

    def _build_row(self, entry: apps.AppEntry, index: int) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.add_css_class("peel-launcher-row")
        row.set_activatable(True)
        content = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=12
        )
        icon = Gtk.Image.new_from_icon_name(
            entry.icon or "application-x-executable"
        )
        icon.set_pixel_size(30)
        icon.add_css_class("peel-launcher-icon")
        if entry.icon and entry.icon.startswith("/") and Path(entry.icon).is_file():
            icon.set_from_file(entry.icon)
            icon.set_pixel_size(30)
        content.append(icon)
        labels = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=1,
            valign=Gtk.Align.CENTER,
        )
        labels.set_hexpand(True)
        name = Gtk.Label(label=entry.name)
        name.add_css_class("peel-launcher-name")
        name.set_xalign(0.0)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        labels.append(name)
        subtitle = entry.comment or entry.generic
        if subtitle:
            comment = Gtk.Label(label=subtitle)
            comment.add_css_class("peel-launcher-comment")
            comment.set_xalign(0.0)
            comment.set_ellipsize(Pango.EllipsizeMode.END)
            labels.append(comment)
        content.append(labels)
        row.set_child(content)
        motion = Gtk.EventControllerMotion()
        motion.connect(
            "motion", lambda *_args, i=index: self._select_index(i, scroll=False)
        )
        row.add_controller(motion)
        return row

    def _on_row_activated(self, _listbox, row) -> None:
        if self._row_build_guard:
            return
        try:
            index = self.rows.index(row)
        except ValueError:
            return
        self._launch_index(index)

    def _select_index(self, index: int, *, scroll: bool = True) -> None:
        if not self.rows or self.listbox is None:
            return
        index = max(0, min(index, len(self.rows) - 1))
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
        self._launch_index(self.selected_index)

    def _launch_index(self, index: int) -> None:
        if not (0 <= index < len(self.results)):
            return
        entry = self.results[index]
        if self.history_path is not None:
            try:
                self.history = frecency.record_launch(
                    self.history_path, entry.desktop_id
                )
            except OSError:
                pass
        # Keep the held application alive just long enough for the timeout to
        # launch the chosen entry, then release it so the process exits.
        self.hide_launcher(quit=False)
        GLib.timeout_add(50, self._do_launch, entry)

    def _do_launch(self, entry: apps.AppEntry) -> bool:
        try:
            launched = apps.launch_entry(entry)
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
        if self._held:
            self._held = False
            self.release()
        return False

    def hide_launcher(self, *, quit: bool = True) -> None:
        window = self.window
        self.window = None
        self.panel = None
        self.entry = None
        self.listbox = None
        self.scroller = None
        self.empty_label = None
        self.rows = []
        self.results = []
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
    if args and args[0] in ("--help", "-h"):
        print(
            "Usage: peel launch\n"
            "Native Peel Launcher: search XDG applications and press Enter.\n"
            "The active backend is selected in Peel Settings or settings.json "
            "(launcher.backend = \"peel\" | \"fuzzel\")."
        )
        return 0
    if args and args[0] == "--version":
        from . import __version__

        print(f"peel-launcher {__version__}")
        return 0
    if args:
        print(
            "peel-launcher: only interactive application mode is available in "
            "this phase",
            file=sys.stderr,
        )
        return 2
    config, style_path, _ok = load_launcher_config()
    display = Gdk.Display.get_default()
    if display is None:
        print("peel-launcher: no Wayland display", file=sys.stderr)
        return 1
    app = LauncherApplication(config, style_path)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
