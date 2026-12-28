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
    from peeldock.actions import ActionsMixin
    from peeldock.context_menu import ContextMenuMixin
    from peeldock.panel import DockPanel
    from peeldock.previews import PreviewMixin

    HAVE_DOCK_GTK = True
except Exception:  # noqa: BLE001 - GTK bindings are optional in the pipx venv
    context_menu_module = None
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
