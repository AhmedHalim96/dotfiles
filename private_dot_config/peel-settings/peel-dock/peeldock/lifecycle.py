"""Service lifecycle, SIGHUP reload and clean shutdown mixin."""

from __future__ import annotations

import shutil
import signal

from gi.repository import Gdk, GLib, Gtk, GtkLayerShell

try:  # GLib 2.80+ moved unix signal sources to GLibUnix.
    from gi.repository import GLibUnix  # noqa: E402
except (ImportError, ValueError):
    GLibUnix = None

from .config import log


class LifecycleMixin:
    def reload(self) -> None:
        if not self.running:
            return
        if self.context_menu_open:
            self.close_context_menu(schedule_hide=False)
        self.close_preview(schedule_panel_hide=False)
        old_config = self.config
        self.load_config()
        self.load_theme()
        new_config = self.config
        if new_config != old_config:
            self.load_entries()
            self.icon_cache.clear()
            self.pixbuf_cache.clear()
            self.rebuild_panels()
        else:
            self.queue_draw()

    def shutdown(self) -> None:
        if not self.running:
            return
        self.running = False
        self.cancel_monitor_retry()
        cancel_check = getattr(self, "monitor_check_id", None)
        if cancel_check is not None:
            try:
                GLib.source_remove(cancel_check)
            except Exception:
                pass
            self.monitor_check_id = None
        if self.context_menu_open:
            self.close_context_menu(schedule_hide=False)
        self.close_preview(schedule_panel_hide=False)
        self.stop_event.set()
        with self.watcher_lock:
            procs = list(self.watcher_procs)
        for proc in procs:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
        for panel in list(self.panels.values()):
            panel.destroy()
        self.panels.clear()
        try:
            Gtk.main_quit()
        except Exception:
            pass

    def signal_quit(self):
        GLib.idle_add(self.shutdown_idle)
        return False

    def shutdown_idle(self) -> bool:
        if self.running:
            self.shutdown()
        return False

    def signal_reload(self):
        if self.running:
            self.reload()
        return True

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> bool:
        if not GtkLayerShell.is_supported():
            log("gtk-layer-shell is not supported by this compositor")
            return False
        self.display = Gdk.Display.get_default()
        if self.display is None:
            log("no Wayland display is available")
            return False
        self.load_config()
        self.load_theme()
        self.load_entries()
        self.initial_state()
        try:
            self.display.connect("monitor-added", lambda *_: self.schedule_monitor_check())
            self.display.connect("monitor-removed", lambda *_: self.schedule_monitor_check())
        except Exception:
            pass
        self.ready = False
        built = self.sync_panels()
        self.ready = True
        if not built:
            # A clean start can race the compositor's first monitor/DPI update
            # or mmsg output. Keep running and retry instead of exiting.
            self.schedule_monitor_retry()

        signal_add = (
            GLibUnix.signal_add
            if GLibUnix is not None and hasattr(GLibUnix, "signal_add")
            else GLib.unix_signal_add
        )
        signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.signal_quit)
        signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, self.signal_quit)
        signal_add(GLib.PRIORITY_DEFAULT, signal.SIGHUP, self.signal_reload)
        self.start_watchers()
        return True
