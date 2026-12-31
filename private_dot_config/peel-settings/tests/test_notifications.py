"""Tests for the notification store, daemon protocol, HUD tracker and CSS."""

from __future__ import annotations

import copy
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

from peelbar import hud
from peelbar.notifications import geometry
from peelbar.notifications.client import decode_state
from peelbar.status.notifications import read_notifications
from peelgen import notifications
from peelgen.generators.bar_gtk import bar_style
from peelgen.notifications import NotificationStore
from peelgen.schema import DEFAULTS, sanitize
from tests.support import PeelTestEnv, minimal_settings


def _rgba_image_data(width: int = 2, height: int = 2) -> list:
    rows = []
    for y in range(height):
        for x in range(width):
            rows.append(bytes([x * 100 % 256, y * 100 % 256, 200, 255]))
    return [width, height, width * 4, True, 8, 4, b"".join(rows)]


class NotificationStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.state_path = self.root / "state.json"

    def _store(self) -> NotificationStore:
        return NotificationStore(self.state_path)

    def test_add_persists_history_and_next_id(self) -> None:
        store = self._store()
        cid, record, replaced = store.add(
            app_name="Firefox",
            summary="Download complete",
            body="file.iso",
            app_icon="firefox",
            actions=["open", "Open File"],
            hints={"urgency": 1, "category": "transfer"},
            expire_timeout=4000,
            now=100.0,
        )
        self.assertEqual(cid, 1)
        self.assertFalse(replaced)
        self.assertEqual(record["summary"], "Download complete")
        self.assertEqual(record["actions"], [{"key": "open", "label": "Open File"}])
        self.assertEqual(record["category"], "transfer")
        self.assertIn(1, store.active_ids)

        reloaded = self._store()
        self.assertEqual(reloaded.dnd, False)
        self.assertEqual(len(reloaded.notifications), 1)
        self.assertEqual(reloaded.notifications[0]["id"], 1)
        self.assertEqual(reloaded.active_ids, set())
        cid2, _record, _ = reloaded.add(app_name="App", summary="Next")
        self.assertEqual(cid2, 2)

    def test_replacement_reuses_id_and_retains_created_at(self) -> None:
        store = self._store()
        cid, first, replaced = store.add(
            app_name="Chat", summary="First", expire_timeout=5000, now=10.0
        )
        self.assertEqual(cid, 1)
        self.assertFalse(replaced)
        cid2, second, replaced2 = store.add(
            app_name="Chat",
            replaces_id=cid,
            summary="Second",
            expire_timeout=9000,
            now=40.0,
        )
        self.assertEqual(cid2, cid)
        self.assertTrue(replaced2)
        self.assertEqual(len(store.notifications), 1)
        self.assertEqual(second["summary"], "Second")
        self.assertEqual(second["created_at"], 10.0)
        self.assertEqual(second["updated_at"], 40.0)
        self.assertEqual(store.active_ids, {1})

        # A replacement for an inactive history record re-activates it.
        store.close(cid, 3)
        self.assertEqual(store.active_ids, set())
        cid3, third, replaced3 = store.add(
            app_name="Chat", replaces_id=cid, summary="Third"
        )
        self.assertEqual(cid3, cid)
        self.assertTrue(replaced3)
        self.assertIn(cid, store.active_ids)
        self.assertIsNone(third["closed_reason"])

        # Unknown replaces_id allocates a fresh id.
        cid4, _rec, replaced4 = store.add(
            app_name="Chat", replaces_id=999, summary="Unknown"
        )
        self.assertNotEqual(cid4, 999)
        self.assertFalse(replaced4)

    def test_timeouts_urgency_and_dnd(self) -> None:
        store = self._store()
        _cid, record, _ = store.add(
            app_name="A", summary="default", expire_timeout=-1
        )
        self.assertEqual(record["expire_timeout"], notifications.DEFAULT_TIMEOUT_MS)
        _cid, record, _ = store.add(
            app_name="A", summary="never", expire_timeout=0
        )
        self.assertEqual(record["expire_timeout"], 0)
        _cid, record, _ = store.add(
            app_name="A", summary="critical", hints={"urgency": 2}
        )
        self.assertEqual(record["expire_timeout"], 0)
        _cid, record, _ = store.add(
            app_name="A", summary="clamped", expire_timeout=10
        )
        self.assertEqual(record["expire_timeout"], 500)
        store.set_dnd(True)
        _cid, record, _ = store.add(
            app_name="A", summary="during dnd", expire_timeout=1000
        )
        self.assertEqual(record["expire_timeout"], 1000)
        self.assertTrue(self._store().dnd)

    def test_close_keeps_history_remove_dismiss_and_clear_delete(self) -> None:
        store = self._store()
        cid, _record, _ = store.add(app_name="A", summary="one")
        closed, was_active = store.close(cid, 3)
        self.assertIsNotNone(closed)
        self.assertTrue(was_active)
        self.assertEqual(store.notifications[0]["closed_reason"], 3)
        self.assertEqual(len(store.notifications), 1)
        _closed_again, was_active_again = store.close(cid, 3)
        self.assertFalse(was_active_again)

        cid2, _record, _ = store.add(app_name="B", summary="two")
        removed, was_active = store.remove(cid2)
        self.assertIsNotNone(removed)
        self.assertTrue(was_active)
        self.assertEqual([item["id"] for item in store.notifications], [cid])

        cid3, _record, _ = store.add(app_name="C", summary="three")
        store.close(cid3, 1)
        derived = store.dismiss(cid)
        self.assertIsNotNone(derived)
        self.assertEqual([item["id"] for item in store.notifications], [cid3])
        self.assertEqual(store.active_ids, set())
        cid4, _record, _ = store.add(app_name="D", summary="four")
        closed_ids = store.clear_all(2)
        self.assertEqual(closed_ids, [cid4])
        self.assertEqual(store.notifications, [])
        self.assertEqual(store.active_ids, set())

    def test_images_are_saved_updated_and_cleaned_up(self) -> None:
        store = self._store()
        hint = _rgba_image_data()
        cid, record, _ = store.add(
            app_name="Screenshot",
            summary="Saved",
            hints={"image-data": hint},
        )
        image_path = Path(record["image_path"])
        self.assertTrue(image_path.is_file())
        self.assertEqual(image_path.parent, (self.root / "images").resolve())
        self.assertEqual(image_path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

        # Removing deletes the generated image.
        store.remove(cid)
        self.assertFalse(image_path.exists())

        # Replacement without an image deletes the previous generated image.
        cid2, first, _ = store.add(
            app_name="Screenshot",
            summary="One",
            hints={"image-data": hint},
        )
        old_path = Path(first["image_path"])
        self.assertTrue(old_path.is_file())
        cid3, second, replaced = store.add(
            app_name="Screenshot",
            replaces_id=cid2,
            summary="Two",
        )
        self.assertEqual(cid3, cid2)
        self.assertTrue(replaced)
        self.assertFalse(old_path.exists())
        self.assertEqual(second["image_path"], "")

        # A replacement that supplies a fresh image writes it in place.
        cid4, with_image, _ = store.add(
            app_name="Screenshot",
            replaces_id=cid3,
            summary="Three",
            hints={"image-data": _rgba_image_data(1, 1)},
        )
        self.assertEqual(cid4, cid3)
        self.assertTrue(Path(with_image["image_path"]).is_file())

        # External image paths are left alone when history is cleared.
        external = self.root / "external.png"
        external.write_bytes(b"keep")
        store.add(
            app_name="App",
            summary="External",
            hints={"image-path": str(external)},
        )
        store.clear_all()
        self.assertTrue(external.is_file())

    def test_history_cap_evicts_oldest_and_deletes_image(self) -> None:
        store = self._store()
        with mock.patch.object(notifications, "MAX_HISTORY", 3):
            cid, record, _ = store.add(
                app_name="A",
                summary="oldest",
                hints={"image-data": _rgba_image_data(1, 1)},
            )
            old_image = Path(record["image_path"])
            for index in range(2, 5):
                store.add(app_name="A", summary=f"n{index}")
        self.assertEqual(len(store.notifications), 3)
        # Store did not enforce patched limit because it reads module constant;
        # assert the newest are kept and the oldest is gone once capped.
        self.assertNotIn(cid, [item["id"] for item in store.notifications])
        self.assertFalse(old_image.exists())

    def test_snapshot_status_grouping_and_relative_time(self) -> None:
        store = self._store()
        store.add(app_name="Firefox", summary="A", body="<b>hi</b>", now=1000.0)
        store.add(
            app_name="Firefox",
            hints={"desktop-entry": "firefox"},
            summary="B",
            now=1005.0,
        )
        store.add(app_name="Kitty", summary="C", now=1010.0)
        state = store.snapshot()
        self.assertEqual(state["active_ids"], [1, 2, 3])
        status = notifications.notification_status_from_state(state)
        self.assertEqual(status["count"], 3)
        self.assertFalse(status["dnd"])
        self.assertIn("3", status["tooltip"])
        groups = notifications.group_by_app(state["notifications"])
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["app_name"], "Kitty")
        self.assertEqual(len(groups[0]["items"]), 1)
        self.assertEqual(groups[1]["app_name"], "Firefox")
        self.assertEqual(len(groups[1]["items"]), 2)
        # Same desktop entry groups Firefox notifications together.
        grouped = notifications.group_by_app(
            [
                {"app_id": "firefox", "app_name": "Firefox", "summary": "A"},
                {
                    "app_id": "firefox",
                    "desktop_entry": "firefox",
                    "app_name": "Firefox",
                    "summary": "B",
                },
            ]
        )
        self.assertEqual(len(grouped), 1)
        self.assertEqual(len(grouped[0]["items"]), 2)

        self.assertEqual(notifications.relative_time(1000, now=1010), "now")
        self.assertEqual(notifications.relative_time(1000, now=1120), "2m")
        self.assertEqual(notifications.relative_time(1000, now=1000 + 7200), "2h")
        self.assertEqual(
            notifications.relative_time(1000, now=1000 + 3 * 86400), "3d"
        )
        self.assertEqual(notifications.relative_time("bad"), "")

    def test_hints_and_action_normalisation(self) -> None:
        self.assertEqual(
            notifications.normalize_actions(
                ["default", "Open", "open", "Open", "", "Ignored", "x"]
            ),
            [
                {"key": "default", "label": "Open"},
                {"key": "open", "label": "Open"},
            ],
        )
        self.assertEqual(notifications.normalize_actions("bad"), [])
        hints = notifications.extract_hints(
            {
                "urgency": 9,
                "image-path": "file:///tmp/a%20b.png",
                "resident": 1,
                "transient": True,
                "value": 42.5,
                "desktop-entry": "firefox",
            }
        )
        self.assertEqual(hints["urgency"], 2)
        self.assertEqual(hints["image_path"], "/tmp/a b.png")
        self.assertTrue(hints["resident"])
        self.assertTrue(hints["transient"])
        self.assertEqual(hints["progress"], 42.5)
        self.assertEqual(hints["desktop_entry"], "firefox")
        self.assertIsNone(
            notifications.extract_hints({"value": 150})["progress"]
        )

    def test_png_encoder_validates_inputs(self) -> None:
        raw = notifications.png_bytes_from_image_data(_rgba_image_data(1, 1))
        self.assertIsNotNone(raw)
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        # Width/height live in the IHDR chunk payload.
        width, height = struct.unpack(">II", raw[16:24])
        self.assertEqual((width, height), (1, 1))
        self.assertIsNotNone(zlib.decompress(raw[raw.find(b"IDAT") + 4 : -12]))
        self.assertIsNone(notifications.png_bytes_from_image_data("bad"))
        self.assertIsNone(
            notifications.png_bytes_from_image_data([0, 10, 0, True, 8, 4, b""])
        )
        self.assertIsNone(
            notifications.png_bytes_from_image_data([10, 10, 0, True, 8, 4, b"x"])
        )

    def test_read_notifications_status_from_file(self) -> None:
        store = self._store()
        store.add(app_name="A", summary="hi")
        state = read_notifications(self.state_path)
        self.assertEqual(state["count"], 1)
        self.assertFalse(state["dnd"])
        store.set_dnd(True)
        state = read_notifications(self.state_path)
        self.assertTrue(state["dnd"])
        self.assertEqual(state["tooltip"], "Do Not Disturb")
        self.assertEqual(
            read_notifications(self.root / "missing.json")["count"], 0
        )

    def test_decode_state_handles_variants_and_bad_payloads(self) -> None:
        self.assertEqual(
            decode_state([b'{"dnd": true}']), {"dnd": True}
        )
        self.assertEqual(decode_state('{"dnd": false}'), {"dnd": False})
        self.assertIsNone(decode_state("not-json"))
        self.assertIsNone(decode_state([42]))
        self.assertIsNone(decode_state([]))


class HudTrackerTests(unittest.TestCase):
    def test_keyboard_suppresses_baseline_and_emits_changes(self) -> None:
        tracker = hud.HudTracker()
        self.assertIsNone(tracker.keyboard("English (US)"))
        self.assertIsNone(tracker.keyboard("English (US)"))
        spec = tracker.keyboard("Arabic")
        self.assertIsNotNone(spec)
        self.assertEqual(spec["kind"], "keyboard")
        self.assertEqual(spec["title"], "Arabic")
        self.assertIn("Keyboard Layout", spec["subtitle"])

    def test_audio_hud_reports_volume_mute_and_progress(self) -> None:
        tracker = hud.HudTracker()
        state = {
            "volume": 40,
            "is_muted": False,
            "active_sink": "Speakers",
            "icon": "󰕿",
        }
        self.assertIsNone(tracker.audio(state))
        spec = tracker.audio(
            {
                "volume": 70,
                "is_muted": False,
                "active_sink": "Speakers",
                "icon": "󰕿",
            }
        )
        self.assertEqual(spec["title"], "70%")
        self.assertAlmostEqual(spec["progress"], 0.7)
        self.assertFalse(spec["muted"])
        muted = tracker.audio(
            {
                "volume": 70,
                "is_muted": True,
                "active_sink": "Headset",
                "icon": "󰝟",
            }
        )
        self.assertEqual(muted["title"], "Muted")
        self.assertTrue(muted["muted"])
        self.assertEqual(muted["subtitle"], "Headset")
        louder = tracker.audio(
            {
                "volume": 71,
                "is_muted": True,
                "active_sink": "Headset",
                "icon": "󰝟",
            }
        )
        self.assertIsNotNone(louder)
        self.assertEqual(louder["title"], "Muted")
        self.assertAlmostEqual(louder["progress"], 0.71)
        self.assertIsNone(
            tracker.audio(
                {
                    "volume": 71,
                    "is_muted": True,
                    "active_sink": "Headset",
                    "icon": "󰝟",
                }
            )
        )

    def test_bluetooth_hud_connect_disconnect_and_battery(self) -> None:
        tracker = hud.HudTracker()
        off = {"enabled": False, "connected": False, "icon": "󰂲"}
        self.assertIsNone(tracker.bluetooth(off))
        on = {"enabled": True, "connected": False, "icon": "󰂯"}
        spec = tracker.bluetooth(on)
        self.assertEqual(spec["title"], "Bluetooth")
        self.assertEqual(spec["subtitle"], "On")
        connected = {
            "enabled": True,
            "connected": True,
            "connected_name": "Headphones",
            "connected_battery": "80%",
            "icon": "󰋋",
        }
        spec = tracker.bluetooth(connected)
        self.assertEqual(spec["title"], "Headphones")
        self.assertEqual(spec["subtitle"], "Connected · 80%")
        self.assertIsNone(tracker.bluetooth(dict(connected)))
        self.assertIsNone(tracker.bluetooth(dict(connected)))
        # Battery-only drift is coalesced into 5% steps.
        self.assertIsNone(
            tracker.bluetooth(dict(connected, connected_battery="79%"))
        )
        self.assertIsNone(
            tracker.bluetooth(dict(connected, connected_battery="76%"))
        )
        step = tracker.bluetooth(dict(connected, connected_battery="75%"))
        self.assertEqual(step["subtitle"], "Connected · 75%")
        self.assertIsNone(
            tracker.bluetooth(dict(connected, connected_battery="72%"))
        )
        self.assertEqual(
            tracker.bluetooth(
                dict(connected, connected_battery="70%")
            )["subtitle"],
            "Connected · 70%",
        )
        disconnected = {"enabled": True, "connected": False, "icon": "󰂯"}
        spec = tracker.bluetooth(disconnected)
        self.assertEqual(spec["subtitle"], "On")
        ignored = {
            "enabled": True,
            "connected": True,
            "connected_name": "Connected",
            "icon": "󰂱",
        }
        self.assertEqual(hud.bluetooth_hud(ignored)["title"], "Bluetooth")

    def test_brightness_hud_suppresses_baseline_and_emits_changes(self) -> None:
        tracker = hud.HudTracker()
        self.assertIsNone(
            tracker.brightness({"pct": 30, "icon": "󰃞"})
        )
        self.assertIsNone(
            tracker.brightness({"pct": 30, "icon": "󰃞"})
        )
        spec = tracker.brightness({"pct": 65, "icon": "󰃟"})
        self.assertIsNotNone(spec)
        self.assertEqual(spec["kind"], "brightness")
        self.assertEqual(spec["title"], "65%")
        self.assertEqual(spec["subtitle"], "Brightness")
        self.assertAlmostEqual(spec["progress"], 0.65)

    def test_power_hud_handles_connect_charge_and_battery_alerts(self) -> None:
        tracker = hud.HudTracker()
        battery = {
            "capacity": 80,
            "connected": False,
            "state": "discharging",
            "icon": "󰁺",
        }
        self.assertIsNone(tracker.power(battery))
        # Percentage drift on battery must not spam the HUD.
        self.assertIsNone(
            tracker.power(dict(battery, capacity=78))
        )
        plugged = dict(battery, capacity=78, connected=True, state="charging")
        spec = tracker.power(plugged)
        self.assertEqual(spec["title"], "Charging")
        self.assertEqual(spec["tone"], "charging")
        self.assertAlmostEqual(spec["progress"], 0.78)
        full = tracker.power(
            dict(plugged, state="full", capacity=100)
        )
        self.assertEqual(full["title"], "Fully charged")
        self.assertEqual(full["tone"], "connected")
        unplugged = tracker.power(
            dict(full, connected=False, state="discharging", capacity=100)
        )
        self.assertEqual(unplugged["title"], "On battery")
        self.assertEqual(unplugged["tone"], "battery")
        low = tracker.power(
            dict(unplugged, state="low", capacity=25)
        )
        self.assertEqual(low["title"], "Low battery")
        self.assertEqual(low["tone"], "low")
        critical = tracker.power(
            dict(unplugged, state="critical", capacity=10)
        )
        self.assertEqual(critical["title"], "Critical battery")
        self.assertEqual(critical["tone"], "critical")

    def test_backlight_signature_reads_sysfs_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(hud.backlight_signature(root), ())
            device = root / "amdgpu_bl0"
            device.mkdir()
            (device / "brightness").write_text("100\n", encoding="utf-8")
            (device / "max_brightness").write_text("1000\n", encoding="utf-8")
            self.assertEqual(
                hud.backlight_signature(root),
                (("amdgpu_bl0", 100, 1000),),
            )
            (device / "brightness").write_text("250\n", encoding="utf-8")
            self.assertEqual(
                hud.backlight_signature(root),
                (("amdgpu_bl0", 250, 1000),),
            )

    def test_brightness_watcher_emits_debounced_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "backlight"
            device.mkdir()
            (device / "brightness").write_text("100\n", encoding="utf-8")
            (device / "max_brightness").write_text("1000\n", encoding="utf-8")
            received: list[dict] = []
            event = threading.Event()

            def callback(state: dict) -> None:
                received.append(state)
                event.set()

            watcher = hud.BrightnessWatcher(
                callback, debounce=0.02, interval=0.01, root=root
            )
            self.addCleanup(watcher.stop)
            with mock.patch(
                "peelbar.status.audio.read_brightness",
                return_value={"pct": 25, "icon": "󰃞"},
            ):
                watcher.start()
                (device / "brightness").write_text("250\n", encoding="utf-8")
                self.assertTrue(event.wait(1.5))
            self.assertEqual(received[-1]["pct"], 25)


class NotificationGeometryTests(unittest.TestCase):
    def test_drawer_height_accounts_for_bar_exclusive_zone(self) -> None:
        height = geometry.drawer_height(1080, 30)
        self.assertEqual(
            height,
            1080
            - 30
            - geometry.DRAWER_TOP_GAP
            - geometry.DRAWER_BOTTOM_GAP,
        )
        # The explicit surface plus its top gap fits inside the usable area
        # while leaving the bottom gap on screen.
        self.assertLessEqual(
            geometry.DRAWER_TOP_GAP + height + geometry.DRAWER_BOTTOM_GAP,
            1080 - 30,
        )
        self.assertEqual(geometry.drawer_height(50, 30), 2)
        self.assertEqual(
            geometry.drawer_height(900, 26, top_gap=4, bottom_gap=10),
            860,
        )
        self.assertGreater(geometry.TOAST_TOP_GAP, 0)
        self.assertGreater(geometry.HUD_TOP_GAP, 0)


class NotificationServiceTests(unittest.TestCase):
    def test_notify_service_unit_is_generated(self) -> None:
        from peelgen import outputs
        from peelgen.generators.notify import (
            SERVICE_NAME,
            UI_SERVICE_NAME,
            notify_service,
            notify_ui_service,
        )
        from peelgen.schema import TargetDirs

        self.assertEqual(SERVICE_NAME, "peel-notify.service")
        unit = notify_service()
        self.assertIn("Conflicts=swaync.service", unit)
        self.assertIn(
            "ExecStart=/usr/bin/python3 -u "
            "%h/.config/peel-settings/peelbar/notifications/daemon.py",
            unit,
        )
        self.assertIn("WantedBy=graphical-session.target", unit)
        self.assertEqual(UI_SERVICE_NAME, "peel-notify-ui.service")
        ui_unit = notify_ui_service()
        self.assertIn("Conflicts=swaync.service", ui_unit)
        self.assertIn(
            "ExecStart=/usr/bin/python3 -u "
            "%h/.config/peel-settings/peelbar/notifications/overlay.py",
            ui_unit,
        )
        self.assertIn("PEEL_BAR_CONFIG=%h/.config/peel-bar/config.json", ui_unit)
        self.assertIn("WantedBy=graphical-session.target", ui_unit)
        dirs = TargetDirs()
        paths = outputs.generated_paths(dirs)
        self.assertEqual(
            paths["notify_service"],
            dirs.systemd_user / "peel-notify.service",
        )
        self.assertEqual(
            paths["notify_ui_service"],
            dirs.systemd_user / "peel-notify-ui.service",
        )
        expected = outputs.build_outputs(
            minimal_settings(), dirs, revision=1
        )
        self.assertEqual(expected["notify_service"], unit)
        self.assertEqual(expected["notify_ui_service"], ui_unit)


class NotificationBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _env(self) -> PeelTestEnv:
        env = PeelTestEnv(self.root)
        env.start(self, minimal_settings())
        return env

    def test_sanitize_notification_backend_defaults_and_values(self) -> None:
        defaults = json.loads(json.dumps(DEFAULTS))
        self.assertEqual(sanitize(defaults)["notifications"]["backend"], "gtk")
        defaults["notifications"] = {"backend": "swaync"}
        self.assertEqual(
            sanitize(defaults)["notifications"]["backend"], "swaync"
        )
        defaults["notifications"] = {"backend": "unknown"}
        self.assertEqual(sanitize(defaults)["notifications"]["backend"], "gtk")

    def test_swaync_status_probe_stays_neutral(self) -> None:
        state = read_notifications(self.root / "missing.json", backend="swaync")
        self.assertEqual(state["count"], 0)
        self.assertFalse(state["dnd"])
        self.assertIn("SwayNC", state["tooltip"])

    def test_switch_backend_transfers_notification_service_ownership(self) -> None:
        from peelgen import notify_runtime

        env = self._env()
        env.write_unit_files()
        dirs = env.target_dirs()

        switched, detail = notify_runtime.switch_backend(dirs, "swaync")
        self.assertTrue(switched, detail)
        units = env.systemctl_state()["units"]
        self.assertEqual(units["peel-notify.service"]["ActiveState"], "inactive")
        self.assertEqual(
            units["peel-notify.service"]["UnitFileState"], "disabled"
        )
        self.assertEqual(units["swaync.service"]["ActiveState"], "active")
        self.assertEqual(units["swaync.service"]["UnitFileState"], "enabled")
        self.assertEqual(units["swaync.service"]["LoadState"], "loaded")

        switched, detail = notify_runtime.switch_backend(dirs, "gtk")
        self.assertTrue(switched, detail)
        units = env.systemctl_state()["units"]
        self.assertEqual(units["swaync.service"]["ActiveState"], "inactive")
        self.assertEqual(units["swaync.service"]["UnitFileState"], "masked")
        self.assertEqual(units["swaync.service"]["LoadState"], "masked")
        self.assertEqual(units["peel-notify.service"]["ActiveState"], "active")
        self.assertEqual(
            units["peel-notify.service"]["UnitFileState"], "enabled"
        )
        active = [
            name
            for name in ("peel-notify.service", "swaync.service")
            if units[name]["ActiveState"] == "active"
        ]
        self.assertEqual(active, ["peel-notify.service"])

    def test_switch_to_swaync_requires_client_binary(self) -> None:
        from peelgen import notify_runtime

        env = self._env()
        env.write_unit_files()
        (env.bin / "swaync-client").unlink()
        switched, detail = notify_runtime.switch_backend(
            env.target_dirs(), "swaync"
        )
        self.assertFalse(switched)
        self.assertIn("swaync-client", detail)
        units = env.systemctl_state()["units"]
        self.assertEqual(units["peel-notify.service"]["ActiveState"], "active")
        self.assertEqual(units["swaync.service"]["ActiveState"], "inactive")

    def test_overlay_lifecycle_follows_backend(self) -> None:
        from peelgen import notify_runtime

        env = self._env()
        env.write_unit_files()
        dirs = env.target_dirs()
        ui = "peel-notify-ui.service"

        disabled, detail = notify_runtime.set_overlay_enabled(dirs, False)
        self.assertTrue(disabled, detail)
        units = env.systemctl_state()["units"]
        self.assertEqual(units[ui]["ActiveState"], "inactive")
        self.assertEqual(units[ui]["UnitFileState"], "disabled")

        def sync(backend: str) -> None:
            ok, detail = notify_runtime.sync_overlay(dirs, backend)
            self.assertTrue(ok, detail)

        sync("gtk")
        units = env.systemctl_state()["units"]
        self.assertEqual(units[ui]["ActiveState"], "active")
        self.assertEqual(units[ui]["UnitFileState"], "enabled")
        self.assertFalse(notify_runtime.overlay_required("swaync"))
        self.assertTrue(notify_runtime.overlay_required("gtk"))

        sync("swaync")
        units = env.systemctl_state()["units"]
        self.assertEqual(units[ui]["ActiveState"], "inactive")
        self.assertEqual(units[ui]["UnitFileState"], "disabled")

        sync("gtk")
        switched, detail = notify_runtime.switch_backend(dirs, "swaync")
        self.assertTrue(switched, detail)
        units = env.systemctl_state()["units"]
        self.assertEqual(units[ui]["ActiveState"], "inactive")
        self.assertEqual(units[ui]["UnitFileState"], "disabled")
        self.assertEqual(units["peel-notify.service"]["ActiveState"], "inactive")
        self.assertEqual(units["swaync.service"]["ActiveState"], "active")

        switched, detail = notify_runtime.switch_backend(dirs, "gtk")
        self.assertTrue(switched, detail)
        units = env.systemctl_state()["units"]
        self.assertEqual(units[ui]["ActiveState"], "inactive")
        self.assertEqual(units["peel-notify.service"]["ActiveState"], "active")
        sync("gtk")
        units = env.systemctl_state()["units"]
        self.assertEqual(units[ui]["ActiveState"], "active")
        self.assertEqual(units[ui]["UnitFileState"], "enabled")

    def test_bridge_status_and_actions_for_both_backends(self) -> None:
        from peelbar.notifications import bridge

        settings = self.root / "settings.json"
        self.assertEqual(bridge.current_backend(settings), "gtk")
        settings.write_text(
            json.dumps({"notifications": {"backend": "swaync"}}),
            encoding="utf-8",
        )
        self.assertEqual(bridge.current_backend(settings), "swaync")
        settings.write_text(
            json.dumps({"notifications": {"backend": "invalid"}}),
            encoding="utf-8",
        )
        self.assertEqual(bridge.current_backend(settings), "gtk")

        empty = bridge.eww_status_from_state({"dnd": False, "notifications": []})
        self.assertEqual(empty["alt"], "none")
        self.assertEqual(empty["count"], 0)
        self.assertFalse(empty["dnd"])
        active = bridge.eww_status_from_state(
            {"dnd": False, "notifications": [{"id": 1}]}
        )
        self.assertEqual(active["alt"], "notification")
        self.assertEqual(active["count"], 1)
        self.assertEqual(active["icon"], "")
        dnd = bridge.eww_status_from_state(
            {"dnd": True, "notifications": [{"id": 1}]}
        )
        self.assertEqual(dnd["alt"], "dnd-none")
        self.assertEqual(dnd["icon"], "")
        self.assertEqual(dnd["tooltip"], "Do Not Disturb")

        calls = []
        with mock.patch.object(
            bridge.shutil, "which", return_value="/usr/bin/swaync-client"
        ), mock.patch.object(
            bridge.subprocess, "run", side_effect=lambda *a, **k: calls.append((a, k)) or mock.Mock(returncode=0)
        ):
            self.assertTrue(bridge.perform_action("toggle-dnd", "swaync"))
            self.assertTrue(bridge.perform_action("clear-all", "swaync"))
            self.assertTrue(bridge.perform_action("open-drawer", "swaync"))
        self.assertIn(["/usr/bin/swaync-client", "--toggle-dnd"], [c[0][0] for c in calls])
        self.assertIn(["/usr/bin/swaync-client", "--close-all"], [c[0][0] for c in calls])
        self.assertIn(["/usr/bin/swaync-client", "--open-panel"], [c[0][0] for c in calls])

        with mock.patch.object(
            bridge, "_gtk_action", return_value=True
        ) as gtk_action:
            self.assertTrue(bridge.perform_action("toggle-drawer", "gtk"))
            gtk_action.assert_called_once_with("toggle-drawer")
        self.assertFalse(bridge.perform_action("bogus", "gtk"))

    def test_notification_client_dispatches_drawer_signal(self) -> None:
        from types import SimpleNamespace

        from peelbar.notifications.client import NotificationClient
        from peelgen.notifications import UI_INTERFACE

        drawers: list[str] = []
        client = NotificationClient(lambda _state: None, on_drawer=drawers.append)
        message = SimpleNamespace(
            message_type=SimpleNamespace(name="SIGNAL"),
            interface=UI_INTERFACE,
            member="DrawerRequested",
            body=["open"],
        )
        self.assertFalse(client._on_message(message))
        self.assertEqual(drawers, ["open"])


class NotificationStyleTests(unittest.TestCase):
    def test_notification_images_are_scaled_to_compact_thumbnails(self) -> None:
        from peelbar.notifications import images

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wide = root / "wide.png"
            wide.write_bytes(
                notifications.png_bytes_from_image_data(_rgba_image_data(400, 200))
            )
            fitted = images.fit_notification_image(
                str(wide), *images.NOTIFICATION_IMAGE_TOAST_MAX
            )
            self.assertIsNotNone(fitted)
            self.assertEqual((fitted.get_width(), fitted.get_height()), (192, 96))

            tall = root / "tall.png"
            tall.write_bytes(
                notifications.png_bytes_from_image_data(_rgba_image_data(100, 400))
            )
            fitted = images.fit_notification_image(
                str(tall), *images.NOTIFICATION_IMAGE_DRAWER_MAX
            )
            self.assertIsNotNone(fitted)
            self.assertEqual((fitted.get_width(), fitted.get_height()), (30, 120))

            tiny = root / "tiny.png"
            tiny.write_bytes(
                notifications.png_bytes_from_image_data(_rgba_image_data(20, 10))
            )
            fitted = images.fit_notification_image(
                str(tiny), *images.NOTIFICATION_IMAGE_DRAWER_MAX
            )
            self.assertIsNotNone(fitted)
            self.assertEqual((fitted.get_width(), fitted.get_height()), (20, 10))

            self.assertIsNone(
                images.fit_notification_image(
                    str(root / "missing.png"), *images.NOTIFICATION_IMAGE_TOAST_MAX
                )
            )
            bad = root / "bad.png"
            bad.write_bytes(b"not an image")
            self.assertIsNone(
                images.fit_notification_image(
                    str(bad), *images.NOTIFICATION_IMAGE_TOAST_MAX
                )
            )

    def test_bar_style_includes_notification_overlays(self) -> None:
        style = bar_style(minimal_settings())
        for selector in (
            "window.peel-toast-window",
            ".peel-toast-stack",
            ".peel-drawer",
            ".peel-notify-bell-icon",
            ".peel-hud",
            ".peel-hud-progress",
            ".peel-hud.hud-brightness",
            ".peel-hud.hud-power",
            "hud-tone-critical",
            "hud-muted",
        ):
            self.assertIn(selector, style)


_DAEMON_HARNESS = textwrap.dedent(
    r"""
    import asyncio
    import json
    import os
    import signal
    import subprocess
    import sys
    import time
    from pathlib import Path

    repo = Path(sys.argv[1])
    state_path = Path(sys.argv[2])
    daemon = repo / "peelbar/notifications/daemon.py"

    from dbus_next.aio import MessageBus
    from dbus_next.constants import BusType, MessageType
    from dbus_next.message import Message
    from dbus_next import Variant

    def variant_hints(hints):
        result = {}
        for key, value in (hints or {}).items():
            if isinstance(value, bool):
                result[key] = Variant("b", value)
            elif isinstance(value, int):
                result[key] = Variant("y" if 0 <= value <= 255 else "i", value)
            else:
                result[key] = Variant("s", str(value))
        return result


    async def main():
        bus = await MessageBus(bus_type=BusType.SESSION).connect()
        signals = []
        bus.add_message_handler(
            lambda msg: signals.append(msg) or False
        )
        for rule in (
            "type='signal',interface='org.freedesktop.Notifications',member='NotificationClosed'",
            "type='signal',interface='org.freedesktop.Notifications',member='ActionInvoked'",
            "type='signal',interface='dev.ahmed.PeelNotify',member='Changed'",
            "type='signal',interface='dev.ahmed.PeelNotify',member='DrawerRequested'",
        ):
            await bus.call(
                Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="AddMatch",
                    signature="s",
                    body=[rule],
                )
            )

        env = os.environ.copy()
        env["PEEL_NOTIFY_STATE"] = str(state_path)

        async def start_daemon():
            proc = subprocess.Popen(
                [sys.executable, "-u", str(daemon)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(80):
                try:
                    await call(
                        "dev.ahmed.PeelNotify",
                        "/dev/ahmed/PeelNotify",
                        "dev.ahmed.PeelNotify",
                        "GetState",
                    )
                    return proc
                except Exception:
                    await asyncio.sleep(0.05)
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"daemon did not start: {out} {err}")

        async def stop_daemon(proc):
            proc.send_signal(signal.SIGTERM)
            try:
                await asyncio.to_thread(proc.wait, 3)
            except Exception:
                proc.kill()
                proc.wait()
            await asyncio.sleep(0.15)

        async def call(dest, path, iface, member, sig="", body=None):
            msg = Message(
                destination=dest,
                path=path,
                interface=iface,
                member=member,
                signature=sig or "",
                body=body or [],
            )
            reply = await bus.call(msg)
            if reply.message_type == MessageType.ERROR:
                raise RuntimeError(f"{member}: {reply.error_name} {reply.body}")
            return reply.body

        async def notify(app, rid, summary, actions=(), hints=None, timeout=5000, body=""):
            result = await call(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "Notify",
                "susssasa{sv}i",
                [
                    app,
                    rid,
                    "",
                    summary,
                    body,
                    list(actions),
                    variant_hints(hints),
                    timeout,
                ],
            )
            return int(result[0])

        async def ui(member, sig="", body=None):
            return await call(
                "dev.ahmed.PeelNotify",
                "/dev/ahmed/PeelNotify",
                "dev.ahmed.PeelNotify",
                member,
                sig,
                body,
            )

        async def state():
            raw = (await ui("GetState"))[0]
            return json.loads(raw)

        proc = await start_daemon()
        try:
            info = await call(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "GetServerInformation",
            )
            assert info[0] == "Peel Notifications" and info[3] == "1.2", info
            caps = (
                await call(
                    "org.freedesktop.Notifications",
                    "/org/freedesktop/Notifications",
                    "org.freedesktop.Notifications",
                    "GetCapabilities",
                )
            )[0]
            for wanted in (
                "actions",
                "body",
                "body-markup",
                "icon-static",
                "persistence",
            ):
                assert wanted in caps, caps

            nid = await notify(
                "App", 0, "Hello", ["default", "Open", "extra", "Extra"],
                {"urgency": 1}, 5000, "Body"
            )
            assert nid == 1, nid
            st = await state()
            assert st["active_ids"] == [1], st
            rec = st["notifications"][0]
            assert rec["summary"] == "Hello" and rec["body"] == "Body"
            assert rec["actions"][1]["label"] == "Extra"

            # Replacement reuses the id and stays active.
            nid2 = await notify(
            "App", nid, "Replaced", ["default", "Open"], timeout=0
        )
            assert nid2 == nid, nid2
            st = await state()
            assert len(st["notifications"]) == 1, st
            assert st["notifications"][0]["summary"] == "Replaced"

            # Resident notification survives an action, non-resident closes.
            await ui("InvokeAction", "us", [nid, "default"])
            st = await state()
            assert st["active_ids"] == [], st
            assert st["notifications"][0]["closed_reason"] == 2, st
            assert any(
                m.interface == "org.freedesktop.Notifications"
                and m.member == "ActionInvoked"
                and m.body == [nid, "default"]
                for m in signals
            ), [(m.member, m.body) for m in signals]
            assert any(
                m.member == "NotificationClosed" and m.path == "/org/freedesktop/Notifications"
                and m.body == [nid, 2]
                for m in signals
            ), [(m.member, m.body) for m in signals]

            resident = await notify(
                "App", 0, "Resident", ["default", "Open"], {"resident": True}, 0
            )
            await ui("InvokeAction", "us", [resident, "default"])
            st = await state()
            assert resident in st["active_ids"], st

            # CloseNotification keeps history, marks inactive with reason 3.
            await call(
                "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications",
                "CloseNotification",
                "u",
                [resident],
            )
            st = await state()
            rec = [n for n in st["notifications"] if n["id"] == resident][0]
            assert rec["closed_reason"] == 3 and resident not in st["active_ids"], st

            # Timeout expiry emits reason 1 and keeps history.
            expiring = await notify("Timer", 0, "Bye", timeout=550)
            await asyncio.sleep(1.0)
            st = await state()
            rec = [n for n in st["notifications"] if n["id"] == expiring][0]
            assert rec["closed_reason"] == 1, st
            assert expiring not in st["active_ids"], st
            assert any(
                m.member == "NotificationClosed" and m.body == [expiring, 1]
                for m in signals
            ), [(m.member, m.body) for m in signals]

            # ToggleDnd round-trips and RequestDrawer emits the UI signal.
            assert (await ui("ToggleDnd"))[0] is True
            st = await state()
            assert st["dnd"] is True, st
            assert (await ui("ToggleDnd"))[0] is False
            st = await state()
            assert st["dnd"] is False, st
            await ui("RequestDrawer", "s", ["open"])
            await ui("RequestDrawer", "s", ["bogus"])
            await asyncio.sleep(0.1)
            drawer_signals = [
                m.body for m in signals
                if m.interface == "dev.ahmed.PeelNotify"
                and m.member == "DrawerRequested"
            ]
            assert drawer_signals == [["open"], ["toggle"]], drawer_signals

            # DND holds a notification's timeout until DND is turned off.
            await ui("SetDnd", "b", [True])
            st = await state()
            assert st["dnd"] is True, st
            held = await notify("Held", 0, "Wait", timeout=100)
            await asyncio.sleep(0.45)
            st = await state()
            assert held in st["active_ids"], st
            await ui("SetDnd", "b", [False])
            await asyncio.sleep(1.0)
            st = await state()
            assert held not in st["active_ids"], st
            rec = [n for n in st["notifications"] if n["id"] == held][0]
            assert rec["closed_reason"] == 1, st

            # Dismiss removes history; ClearAll removes everything.
            await ui("Dismiss", "u", [held])
            st = await state()
            assert all(n["id"] != held for n in st["notifications"]), st
            await ui("ClearAll")
            st = await state()
            assert st["notifications"] == [], st

            # Persist DND and history across daemon restart.
            await notify("Persist", 0, "Saved", timeout=0)
            await ui("SetDnd", "b", [True])
        finally:
            await stop_daemon(proc)

        proc = await start_daemon()
        try:
            st = await state()
            assert st["dnd"] is True, st
            assert st["active_ids"] == [], st
            assert len(st["notifications"]) == 1, st
            assert st["notifications"][0]["summary"] == "Saved", st
            await ui("SetDnd", "b", [False])
            await ui("ClearAll")
        finally:
            await stop_daemon(proc)
        bus.disconnect()
        print("NOTIFY DAEMON PROTOCOL OK")


    asyncio.run(main())
    """
)


def _system_python_has_dbus() -> bool:
    python = shutil.which("python3") and Path("/usr/bin/python3")
    candidate = "/usr/bin/python3" if Path("/usr/bin/python3").is_file() else sys.executable
    try:
        result = subprocess.run(
            [candidate, "-c", "import dbus_next"],
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


class NotificationDaemonProtocolTests(unittest.TestCase):
    def test_dbus_daemon_protocol_and_restart_persistence(self) -> None:
        if shutil.which("dbus-run-session") is None or not _system_python_has_dbus():
            self.skipTest("dbus-run-session or dbus-next is unavailable")
        repo = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            harness = Path(tmp) / "harness.py"
            harness.write_text(_DAEMON_HARNESS, encoding="utf-8")
            state = Path(tmp) / "peel-notify/state.json"
            result = subprocess.run(
                [
                    "dbus-run-session",
                    "--",
                    "/usr/bin/python3",
                    str(harness),
                    str(repo),
                    str(state),
                ],
                capture_output=True,
                text=True,
                timeout=45,
                cwd=str(repo),
            )
            if result.returncode != 0:
                self.fail(
                    "daemon protocol test failed\nSTDOUT:\n"
                    + result.stdout
                    + "\nSTDERR:\n"
                    + result.stderr
                )
            self.assertIn("NOTIFY DAEMON PROTOCOL OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
