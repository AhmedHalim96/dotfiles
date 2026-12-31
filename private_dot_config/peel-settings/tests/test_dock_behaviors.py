"""Behavior tests for dock context-menu/preview interaction."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

DOCK_DIR = Path(__file__).resolve().parents[1] / "peel-dock"
if str(DOCK_DIR) not in sys.path:
    sys.path.insert(0, str(DOCK_DIR))

try:
    from peeldock import context_menu as context_menu_module
    from peeldock import panel as panel_module
    from peeldock import previews_lifecycle as previews_lifecycle_module
    from peeldock.actions import ActionsMixin
    from peeldock.context_menu import ContextMenuMixin
    from peeldock.panel import DockPanel
    from peeldock.previews import PreviewMixin

    HAVE_DOCK_GTK = True
except Exception:  # noqa: BLE001 - GTK bindings are optional in the pipx venv
    context_menu_module = None
    panel_module = None
    ActionsMixin = None
    ContextMenuMixin = None
    DockPanel = None
    PreviewMixin = None
    HAVE_DOCK_GTK = False


@unittest.skipUnless(HAVE_DOCK_GTK, "GTK bindings unavailable")
class DockContextPreviewTests(unittest.TestCase):
    def test_opening_context_menu_cancels_pending_hover_previews(self) -> None:
        calls = []

        class Panel:
            def cancel_preview_timer(self) -> None:
                calls.append("cancel_timer")

        class FakeDock(ContextMenuMixin):
            panels = {"HDMI-A-1": Panel()}

            def cancel_preview_close(self) -> None:
                calls.append("cancel_close")

            def close_context_menu(self, **kwargs) -> None:
                calls.append(("close_menu", kwargs))

            def close_preview(self, **kwargs) -> None:
                calls.append(("close_preview", kwargs))

            def context_menu_data_for_client(self, _client_id):
                return None

        FakeDock().open_client_context_menu(7, None, 10.0, 10.0)
        self.assertEqual(
            calls,
            [
                "cancel_timer",
                "cancel_close",
                ("close_menu", {"schedule_hide": False, "keep_preview": True}),
                ("close_preview", {"schedule_panel_hide": False}),
            ],
        )

    def test_hover_preview_is_blocked_while_context_menu_is_open(self) -> None:
        fake = SimpleNamespace(
            app=SimpleNamespace(context_menu_open=True),
            dock={"show_previews": True},
            preview_timer_id=123,
        )
        restarted = []
        fake.cancel_preview_timer = lambda: restarted.append("cancel")
        DockPanel.schedule_hover_preview(fake)
        self.assertEqual(restarted, ["cancel"])

        timeout = SimpleNamespace(
            preview_timer_id=99,
            running=True,
            destroying=False,
            app=SimpleNamespace(context_menu_open=True),
            pointer_inside=True,
            hover_index=0,
        )
        self.assertFalse(DockPanel.preview_timeout(timeout))

    def test_open_preview_never_dismisses_context_menu(self) -> None:
        calls = []

        class FakeDock(PreviewMixin):
            running = True
            menu_win = object()

            @property
            def context_menu_open(self) -> bool:
                return True

            def cancel_preview_close(self) -> None:
                calls.append("cancel_close")

            def close_context_menu(self, **kwargs) -> None:
                calls.append(("close_menu", kwargs))

        fake = FakeDock()
        fake.open_preview(SimpleNamespace(destroying=False), 0, 100.0)
        self.assertEqual(calls, [])

    def test_context_menu_uses_triggering_panel_monitor(self) -> None:
        laptop_monitor = SimpleNamespace(
            get_geometry=lambda: SimpleNamespace(width=1536, height=864)
        )
        external_monitor = SimpleNamespace(
            get_geometry=lambda: SimpleNamespace(width=1920, height=1080)
        )

        class FakeContext:
            def add_class(self, _name) -> None:
                pass

        class FakeWindow:
            def get_style_context(self):
                return FakeContext()

            def add(self, _widget) -> None:
                pass

            def set_default_size(self, _w, _h) -> None:
                pass

            def show_all(self) -> None:
                pass

        class FakeBox:
            def __init__(self, **_kwargs) -> None:
                pass

            def set_border_width(self, _width) -> None:
                pass

            def pack_start(self, *_args) -> None:
                pass

        class FakeContent:
            def show_all(self) -> None:
                pass

            def get_preferred_width(self):
                return (100, 180)

            def get_preferred_height(self):
                return (100, 220)

        created = []
        closers = []

        def create_layer_window(monitor, namespace, title, **kwargs):
            created.append((monitor, namespace, title))
            return FakeWindow()

        panel = SimpleNamespace(
            monitor=laptop_monitor,
            cancel_preview_timer=lambda: None,
        )
        external_panel = SimpleNamespace(
            monitor=external_monitor,
            cancel_preview_timer=lambda: None,
        )

        class FakeDock(ContextMenuMixin):
            monitors = {}

            def cancel_preview_close(self) -> None:
                pass

            def close_preview(self, **kwargs) -> None:
                pass

            def context_menu_data_for_client(self, _client_id):
                return {"client_id": 7}

            def _build_context_menu_content(self, _data):
                return FakeContent()

            def _create_menu_closer(self, monitor):
                closers.append(monitor)
                return SimpleNamespace(show_all=lambda: None)

        fake = FakeDock()
        fake.panels = {"eDP-1": panel, "HDMI-A-1": external_panel}
        fake_layer_shell = SimpleNamespace(
            Layer=SimpleNamespace(OVERLAY=3),
            Edge=SimpleNamespace(LEFT=0, RIGHT=1, TOP=2, BOTTOM=3),
            set_anchor=lambda *_args: None,
            set_margin=lambda *_args: None,
        )
        with (
            mock.patch.object(
                context_menu_module, "create_layer_window", create_layer_window
            ),
            mock.patch.object(context_menu_module.Gtk, "Box", FakeBox),
            mock.patch.object(
                context_menu_module, "GtkLayerShell", fake_layer_shell
            ),
        ):
            fake.open_client_context_menu(7, panel, 40.0, 60.0)

        self.assertEqual(closers, [laptop_monitor])
        self.assertEqual(created[0][0], laptop_monitor)
        self.assertEqual(fake.menu_monitor, laptop_monitor)

    def test_grouped_windows_are_collected_from_dock_item(self) -> None:
        windows = [
            {"type": "client", "client_id": 12, "title": "Tab A", "focused": True},
            {"type": "client", "client_id": 15, "title": "Tab B"},
        ]

        class FakeDock(ContextMenuMixin):
            panels = {
                "eDP-1": SimpleNamespace(
                    items=lambda: [{"type": "client", "windows": windows}]
                )
            }

        fake = FakeDock()
        self.assertEqual(
            [window["client_id"] for window in fake.grouped_windows_for_client(12)],
            [12, 15],
        )
        self.assertEqual(fake.grouped_windows_for_client(99), [])

    def test_group_actions_dispatch_to_each_grouped_window(self) -> None:
        calls = []

        class FakeDock(ActionsMixin):
            clients = {
                1: {"id": 1, "is_minimized": False},
                2: {"id": 2, "is_minimized": True},
            }

            def mmsg_dispatch(self, function: str, client_id: int) -> bool:
                calls.append(("dispatch", function, client_id))
                return True

            def restore_or_focus_client(self, client: dict) -> None:
                calls.append(("restore", client["id"]))

            def toggle_client_pin_worker(self, client_id: int) -> None:
                calls.append(("pin", client_id))

            def mmsg_json(self, *_args):
                return {"id": 1}

        self.assertEqual(
            FakeDock.client_ids_argument(" 4, 5,bad,4 ", 9), [4, 5]
        )
        self.assertEqual(FakeDock.client_ids_argument("", 9), [9])
        fake = FakeDock()
        fake.client_action_worker(1, "minimize-all", "1,2,1")
        self.assertEqual(calls, [("dispatch", "minimized", 1)])
        calls.clear()
        fake.client_action_worker(1, "restore-all", "1,2")
        self.assertEqual(calls, [("restore", 2)])
        calls.clear()
        fake.client_action_worker(1, "close-all", "1,2")
        self.assertEqual(
            calls,
            [
                ("dispatch", "killclient", 1),
                ("dispatch", "killclient", 2),
            ],
        )
        calls.clear()
        fake.client_action_worker(1, "pin", "")
        self.assertEqual(calls, [("pin", 1)])

    def test_preview_global_state_uses_live_client_data(self) -> None:
        fake = SimpleNamespace(clients={5: {"id": 5, "is_global": True}})
        self.assertTrue(
            PreviewMixin.client_is_global(fake, {"client_id": 5})
        )
        self.assertFalse(
            PreviewMixin.client_is_global(fake, {"client_id": 6})
        )
        self.assertTrue(
            PreviewMixin.client_is_global(
                fake, {"client_id": 6, "is_global": True}
            )
        )

    def test_preview_floating_state_uses_live_client_data(self) -> None:
        fake = SimpleNamespace(clients={5: {"id": 5, "is_floating": True}})
        self.assertTrue(
            PreviewMixin.client_is_floating(fake, {"client_id": 5})
        )
        self.assertFalse(
            PreviewMixin.client_is_floating(fake, {"client_id": 6})
        )
        self.assertTrue(
            PreviewMixin.client_is_floating(
                fake, {"client_id": 6, "is_floating": True}
            )
        )

    def test_preview_context_menu_requests_window_specific_options(self) -> None:
        calls = []

        class FakeDock(ContextMenuMixin):
            panels = {}

            def cancel_preview_close(self) -> None:
                pass

            def close_context_menu(self, **kwargs) -> None:
                pass

            def close_preview(self, **kwargs) -> None:
                pass

            def context_menu_data_for_client(
                self, client_id: int, from_preview: bool = False
            ):
                calls.append((client_id, from_preview))
                return None

        fake = FakeDock()
        fake.open_client_context_menu(7, None, 0.0, 0.0, preserve_preview=True)
        self.assertEqual(calls, [(7, True)])

    def test_dock_gap_is_slightly_wider_than_before(self) -> None:
        class FakeApp:
            running = True
            context_menu_open = False
            clients = {}
            focused_client_id = None
            dock = {
                "icon_size": 48,
                "magnify": False,
                "magnify_scale": 1.35,
            }

            def windows_for_item(self, _item):
                return []

        panel = DockPanel(FakeApp(), SimpleNamespace(), ("eDP-1",))
        panel.items_cache = [
            {"type": "client", "client_id": 1},
            {"type": "client", "client_id": 2},
        ]
        panel.compute_metrics(1920)
        self.assertEqual(panel.metrics["gap"], 14)

        panel.dock["icon_size"] = 36
        panel.compute_metrics(1920)
        self.assertEqual(panel.metrics["gap"], 11)

    def test_hovering_dock_icon_focuses_its_most_recent_client(self) -> None:
        created = {}

        class FakeApp:
            running = True
            context_menu_open = False
            clients = {7: {"id": 7, "is_focused": False}}
            focused_client_id = None
            dock = {}

            def __init__(self):
                self.focus_calls = []

            def focus_client_by_id(self, client_id: int) -> None:
                self.focus_calls.append(client_id)

            def windows_for_item(self, item):
                return item.get("windows", [])

        app = FakeApp()
        panel = DockPanel(app, SimpleNamespace(), ("eDP-1",))
        panel.pointer_inside = True
        panel.hover_index = 0
        panel.items_cache = [
            {
                "type": "client",
                "client_id": 7,
                "windows": [
                    {"client_id": 8, "focused": False},
                    {"client_id": 7, "focused": False},
                ],
            }
        ]

        def fake_timeout_add(delay_ms, callback, *args):
            created["delay"] = delay_ms
            created["callback"] = callback
            created["args"] = args
            return 55

        with mock.patch.object(
            panel_module.GLib, "timeout_add", side_effect=fake_timeout_add
        ):
            panel.schedule_hover_focus()
        self.assertEqual(created["delay"], 120)
        self.assertEqual(created["args"], (8,))
        self.assertEqual(panel.hover_focus_client_id, 8)

        with mock.patch.object(panel_module.GLib, "source_remove") as remove:
            panel.cancel_hover_focus()
        remove.assert_called_once_with(55)
        self.assertIsNone(panel.hover_focus_client_id)

        panel.hover_focus_client_id = 8
        panel.hover_focus_timeout(8)
        self.assertEqual(app.focus_calls, [8])

    def test_hover_focus_skips_focused_and_non_client_icons(self) -> None:
        class FakeApp:
            running = True
            context_menu_open = False
            clients = {7: {"id": 7, "is_focused": True}}
            focused_client_id = 7
            dock = {}

            def focus_client_by_id(self, client_id: int) -> None:
                raise AssertionError(f"unexpected focus: {client_id}")

            def windows_for_item(self, item):
                return item.get("windows", [])

        panel = DockPanel(FakeApp(), SimpleNamespace(), ("eDP-1",))
        panel.pointer_inside = True
        panel.items_cache = [
            {"type": "client", "client_id": 7, "windows": [{"client_id": 7}]},
            {"type": "separator"},
        ]
        with mock.patch.object(
            panel_module.GLib, "timeout_add", side_effect=AssertionError("scheduled")
        ):
            panel.hover_index = 0
            panel.schedule_hover_focus()
            panel.hover_index = 1
            panel.schedule_hover_focus()
        self.assertIsNone(panel.hover_focus_client_id)

    def test_hover_focus_skips_minimized_windows(self) -> None:
        class FakeApp:
            running = True
            context_menu_open = False
            clients = {}
            focused_client_id = None
            dock = {}

            def focus_client_by_id(self, client_id: int) -> None:
                raise AssertionError(f"unexpected focus: {client_id}")

            def windows_for_item(self, item):
                return item.get("windows", [])

        panel = DockPanel(FakeApp(), SimpleNamespace(), ("eDP-1",))
        panel.pointer_inside = True
        panel.items_cache = [
            {
                "type": "client",
                "client_id": 7,
                "minimized": True,
                "windows": [{"client_id": 7, "minimized": True}],
            },
            {
                "type": "client",
                "client_id": 8,
                "windows": [
                    {"client_id": 8, "minimized": True},
                    {"client_id": 9, "minimized": False},
                ],
            },
        ]
        with mock.patch.object(
            panel_module.GLib, "timeout_add", side_effect=AssertionError("scheduled")
        ):
            panel.hover_index = 0
            panel.schedule_hover_focus()
            self.assertIsNone(panel.hover_focus_client_id)
        created = {}
        with mock.patch.object(
            panel_module.GLib,
            "timeout_add",
            side_effect=lambda delay, callback, *args: (
                created.update(delay=delay, callback=callback, args=args) or 55
            ),
        ):
            panel.hover_index = 1
            panel.schedule_hover_focus()
        self.assertEqual(created["args"], (9,))
        self.assertEqual(panel.hover_focus_client_id, 9)

    def test_preview_hover_focus_skips_minimized_clients(self) -> None:
        calls = []
        fake = SimpleNamespace(
            preview_clients=[{"client_id": 5, "minimized": True}],
            clients={5: {"id": 5, "is_minimized": True}},
            focused_client_id=None,
            preview_win=object(),
            running=True,
            preview_focus_client_id=None,
            preview_focus_timer_id=None,
            cancel_preview_focus=lambda: calls.append("cancel"),
            focus_client_by_id=lambda client_id: calls.append(("focus", client_id)),
        )
        with mock.patch.object(
            previews_lifecycle_module.GLib,
            "timeout_add",
            side_effect=AssertionError("scheduled"),
        ):
            PreviewMixin._focus_preview_hover(fake, ("card", 0))
        self.assertEqual(calls, ["cancel"])
        self.assertIsNone(fake.preview_focus_client_id)
        fake.preview_focus_client_id = 5
        PreviewMixin._preview_focus_timeout(fake, 5)
        self.assertEqual(calls, ["cancel"])

    def test_context_menu_action_closes_preview_before_running_action(self) -> None:
        calls = []

        class FakeDock(ContextMenuMixin):
            menu_client_id = 42
            menu_from_preview = True

            def close_context_menu(self, **kwargs) -> None:
                calls.append(("close_menu", kwargs))

            def close_preview(self, **kwargs) -> None:
                calls.append(("close_preview", kwargs))

            def perform_client_action(
                self, client_id: int, action: str, argument: str
            ) -> None:
                calls.append(("action", client_id, action, argument))

        fake = FakeDock()
        for action in ("fullscreen", "float", "app-task"):
            calls.clear()
            fake._on_context_menu_action(None, action, "builtin:new-window")
            self.assertEqual(
                calls,
                [
                    ("close_menu", {"keep_preview": False}),
                    ("close_preview", {}),
                    ("action", 42, action, "builtin:new-window"),
                ],
            )


if __name__ == "__main__":
    unittest.main()
