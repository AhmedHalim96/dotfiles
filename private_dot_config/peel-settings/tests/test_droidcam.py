"""Tests for DroidCam helpers, command building and schema sanitizing."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from peelgen.schema import DEFAULT_DROIDCAM, DEFAULTS, _sanitize_droidcam, sanitize
from peelui import droidcam


def _make_camera_tree(root: Path) -> tuple[Path, Path]:
    sys_root = root / "sys"
    dev_root = root / "dev"
    sys_root.mkdir()
    dev_root.mkdir()
    cameras = (
        ("video0", "0", "DroidCam", "2"),
        ("video1", "0", "HP TrueVision HD Camera", None),
        ("video2", "0", "Dummy video device (0x0000)", "0"),
    )
    for name, index, label, buffers in cameras:
        entry = sys_root / name
        entry.mkdir()
        (entry / "index").write_text(index + "\n", encoding="utf-8")
        (entry / "name").write_text(label + "\n", encoding="utf-8")
        if buffers is not None:
            (entry / "buffers").write_text(buffers + "\n", encoding="utf-8")
        driver = entry / "device" / "driver"
        driver.parent.mkdir(parents=True)
        driver_target = root / "drivers" / (
            "v4l2loopback" if buffers is not None else "uvcvideo"
        )
        driver_target.mkdir(parents=True, exist_ok=True)
        driver.symlink_to(driver_target)
        (dev_root / name).write_text("", encoding="utf-8")
    # A secondary metadata node is ignored.
    metadata = sys_root / "video3"
    metadata.mkdir()
    (metadata / "index").write_text("1\n", encoding="utf-8")
    (metadata / "name").write_text("Metadata\n", encoding="utf-8")
    (dev_root / "video3").write_text("", encoding="utf-8")
    return sys_root, dev_root


class DroidCamConfigTests(unittest.TestCase):
    def test_parse_droidcam_config_reads_known_values(self) -> None:
        parsed = droidcam.parse_droidcam_config(
            "v4\nip=192.168.1.15\nport=4747\nsize=640x480\n"
            "audio=1\nport=oops\nsize=huge\n"
        )
        self.assertEqual(
            parsed, {"ip": "192.168.1.15", "port": 4747, "size": "640x480"}
        )
        self.assertEqual(
            droidcam.parse_droidcam_config(
                "ip = 10.0.0.7 \nport=5555\nsize=1280x720\n"
            ),
            {"ip": "10.0.0.7", "port": 5555, "size": "1280x720"},
        )
        self.assertEqual(
            droidcam.parse_droidcam_config("port=0\nport=99999\nsize=0x0\n"),
            {"ip": "", "port": 4747, "size": ""},
        )

    def test_read_droidcam_config_handles_missing_file_and_directory(self) -> None:
        self.assertEqual(
            droidcam.read_droidcam_config("/nonexistent/droidcam"),
            {"ip": "", "port": 4747, "size": ""},
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "droidcam"
            path.write_text("ip=192.168.0.2\nport=4748\n", encoding="utf-8")
            self.assertEqual(
                droidcam.read_droidcam_config(path),
                {"ip": "192.168.0.2", "port": 4748, "size": ""},
            )
            self.assertEqual(
                droidcam.read_droidcam_config(tmp),
                {"ip": "", "port": 4747, "size": ""},
            )

    def test_is_valid_size(self) -> None:
        for value in ("640x480", "1280x720", "1920x1080", "320x240"):
            self.assertTrue(droidcam.is_valid_size(value), value)
        for value in ("", "640", "640X480", "0x480", "640x0", "640x480x", "x480"):
            self.assertFalse(droidcam.is_valid_size(value), value)

    def test_resolve_connection_fills_wifi_defaults_only(self) -> None:
        config = {"ip": "192.168.1.15", "port": 4747, "size": "640x480"}
        wifi = droidcam.resolve_connection(
            droidcam.MODE_WIFI, "", 4747, "", config
        )
        self.assertEqual(
            wifi,
            {
                "mode": "wifi",
                "ip": "192.168.1.15",
                "port": 4747,
                "size": "640x480",
            },
        )
        explicit = droidcam.resolve_connection(
            droidcam.MODE_WIFI, "10.0.0.5", 5555, "1280x720", config
        )
        self.assertEqual(explicit["ip"], "10.0.0.5")
        self.assertEqual(explicit["port"], 5555)
        self.assertEqual(explicit["size"], "1280x720")
        adb = droidcam.resolve_connection(
            droidcam.MODE_ADB, "10.0.0.5", "bad", "", config
        )
        self.assertEqual(adb["ip"], "10.0.0.5")
        self.assertEqual(adb["port"], 4747)
        self.assertEqual(adb["size"], "640x480")
        fallback = droidcam.resolve_connection(
            droidcam.MODE_WIFI, "1.2.3.4", 99999, "bad", {}
        )
        self.assertEqual(fallback["port"], 4747)
        self.assertEqual(fallback["size"], "bad")
        config_port = {"ip": "", "port": 5555, "size": ""}
        self.assertEqual(
            droidcam.resolve_connection(
                droidcam.MODE_WIFI, "1.2.3.4", "", "", config_port
            )["port"],
            5555,
        )
        self.assertEqual(
            droidcam.resolve_connection(
                droidcam.MODE_WIFI, "1.2.3.4", "bad", "", config_port
            )["port"],
            5555,
        )


class DroidCamDeviceTests(unittest.TestCase):
    def test_detects_loopback_devices_and_stream_buffers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sys_root, dev_root = _make_camera_tree(root)
            devices = droidcam.list_camera_devices(sys_root, dev_root)
            self.assertEqual(
                [device["path"] for device in devices],
                [
                    str(dev_root / "video1"),
                    str(dev_root / "video0"),
                    str(dev_root / "video2"),
                ],
            )
            physical = devices[0]
            self.assertFalse(physical["virtual"])
            self.assertEqual(physical["driver"], "uvcvideo")
            loopbacks = droidcam.loopback_cameras(devices)
            self.assertEqual(
                [device["path"] for device in loopbacks],
                [str(dev_root / "video0"), str(dev_root / "video2")],
            )
            self.assertEqual(loopbacks[0]["driver"], "v4l2loopback")
            self.assertTrue(loopbacks[0]["virtual"])

            video0 = str(dev_root / "video0")
            video1 = str(dev_root / "video1")
            video2 = str(dev_root / "video2")
            self.assertEqual(
                droidcam.read_stream_buffers(video0, sys_root), 2
            )
            self.assertTrue(droidcam.is_stream_active(video0, sys_root))
            self.assertFalse(droidcam.is_stream_active(video2, sys_root))
            self.assertIsNone(droidcam.read_stream_buffers(video1, sys_root))
            self.assertIsNone(
                droidcam.read_stream_buffers(str(dev_root / "video99"), sys_root)
            )
            self.assertEqual(
                droidcam.device_sysfs_buffers_path(video0, sys_root),
                sys_root / "video0" / "buffers",
            )
            self.assertIsNone(
                droidcam.device_sysfs_buffers_path("/dev/video", sys_root)
            )
            self.assertIsNone(
                droidcam.device_sysfs_buffers_path("/dev/video0/extra", sys_root)
            )

    def test_device_choices_and_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sys_root, dev_root = _make_camera_tree(Path(tmp))
            devices = droidcam.list_camera_devices(sys_root, dev_root)
            video0 = str(dev_root / "video0")
            video2 = str(dev_root / "video2")
            missing = str(dev_root / "video9")
        choices = droidcam.camera_device_choices(devices)
        self.assertEqual(choices[0][0], "")
        self.assertEqual(
            [value for value, _ in choices], ["", video0, video2]
        )
        current = droidcam.camera_device_choices(devices, missing)
        self.assertEqual(current[1][0], missing)
        self.assertIn("not connected", current[1][1])
        self.assertEqual(
            droidcam.resolve_device("", devices)["path"], video0
        )
        self.assertEqual(
            droidcam.resolve_device(video2, devices)["path"], video2
        )
        self.assertIsNone(droidcam.resolve_device(missing, devices))
        self.assertIsNone(droidcam.resolve_device("", []))


class DroidCamCommandTests(unittest.TestCase):
    def test_build_droidcam_command(self) -> None:
        self.assertEqual(
            droidcam.build_droidcam_command(
                "wifi", "192.168.1.15", 4747, "640x480", "/dev/video0", "/usr/bin/droidcam-cli"
            ),
            [
                "/usr/bin/droidcam-cli",
                "-nocontrols",
                "-v",
                "-size=640x480",
                "-dev=/dev/video0",
                "192.168.1.15",
                "4747",
            ],
        )
        self.assertEqual(
            droidcam.build_droidcam_command("adb", "ignored", "5555"),
            ["droidcam-cli", "-nocontrols", "-v", "adb", "5555"],
        )
        with self.assertRaises(ValueError):
            droidcam.build_droidcam_command("wifi", "", 4747)
        with self.assertRaises(ValueError):
            droidcam.build_droidcam_command("wifi", "1.2.3.4", 4747, "bad")
        with self.assertRaises(ValueError):
            droidcam.build_droidcam_command("wifi", "1.2.3.4", 0)
        with self.assertRaises(ValueError):
            droidcam.build_droidcam_command("usb", "1.2.3.4", 4747)

    def test_client_failure_hint_and_log_tail(self) -> None:
        text = (
            "Client v2.2.0\n"
            "Video: /dev/video0\n"
            "Video: Connect failed to 192.168.1.15:4747\n"
            "Connect failed, please try again.\n"
            "\n"
        )
        self.assertEqual(
            droidcam.client_failure_hint(text),
            "Connect failed, please try again.",
        )
        self.assertEqual(droidcam.client_failure_hint("just info\n"), "")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "client.log"
            path.write_text(text, encoding="utf-8")
            lines, hint = droidcam.read_client_log_tail(path)
            self.assertEqual(
                lines,
                [
                    "Video: /dev/video0",
                    "Video: Connect failed to 192.168.1.15:4747",
                    "Connect failed, please try again.",
                ],
            )
            self.assertEqual(hint, "Connect failed, please try again.")
        self.assertEqual(droidcam.read_client_log_tail(None), ([], ""))

    def test_find_droidcam_cli(self) -> None:
        with mock.patch("peelui.droidcam.shutil.which", return_value="/bin/droidcam-cli"):
            self.assertEqual(droidcam.find_droidcam_cli(), "/bin/droidcam-cli")
        with mock.patch("peelui.droidcam.shutil.which", return_value=None):
            self.assertIsNone(droidcam.find_droidcam_cli())


class DroidCamRecordingTests(unittest.TestCase):
    def test_format_elapsed(self) -> None:
        self.assertEqual(droidcam.format_elapsed(-2), "00:00")
        self.assertEqual(droidcam.format_elapsed(0), "00:00")
        self.assertEqual(droidcam.format_elapsed(65), "01:05")
        self.assertEqual(droidcam.format_elapsed(3661), "01:01:01")

    def test_camera_record_path_avoids_collisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            now = datetime(2026, 12, 27, 16, 5, 9)
            first = droidcam.camera_record_path(tmp, now)
            self.assertEqual(first, Path(tmp) / "droidcam-20261227-160509.mp4")
            first.write_bytes(b"x")
            second = droidcam.camera_record_path(tmp, now)
            self.assertEqual(
                second, Path(tmp) / "droidcam-20261227-160509-1.mp4"
            )
            second.write_bytes(b"x")
            first_mkv = droidcam.camera_record_path(tmp, now, ".mkv")
            self.assertEqual(
                first_mkv, Path(tmp) / "droidcam-20261227-160509.mkv"
            )
            first_mkv.write_bytes(b"x")
            (Path(tmp) / "droidcam-20261227-160509-1.mkv").write_bytes(b"x")
            third = droidcam.camera_record_path(tmp, now, ".mkv")
            self.assertEqual(
                third, Path(tmp) / "droidcam-20261227-160509-2.mkv"
            )
        default = droidcam.camera_record_path("   ", now)
        self.assertTrue(
            str(default).startswith(str(Path("~/Videos/Peel").expanduser()))
        )

    def test_find_preview_player_prefers_mpv(self) -> None:
        def which(name: str):
            return {
                "mpv": "/usr/bin/mpv",
                "ffplay": "/usr/bin/ffplay",
            }.get(name)

        with mock.patch("peelui.droidcam.shutil.which", side_effect=which):
            self.assertEqual(
                droidcam.find_preview_player(), ("mpv", "/usr/bin/mpv")
            )
        with mock.patch(
            "peelui.droidcam.shutil.which",
            side_effect=lambda name: "/usr/bin/ffplay" if name == "ffplay" else None,
        ):
            self.assertEqual(
                droidcam.find_preview_player(), ("ffplay", "/usr/bin/ffplay")
            )
        with mock.patch("peelui.droidcam.shutil.which", return_value=None):
            self.assertIsNone(droidcam.find_preview_player())

    def test_preview_and_record_commands(self) -> None:
        mpv = droidcam.host_preview_command("/dev/video0", "mpv", "/usr/bin/mpv")
        self.assertEqual(mpv[0], "/usr/bin/mpv")
        self.assertIn("av://v4l2:/dev/video0", mpv)
        self.assertIn("--title=Peel Camera", mpv)
        ffplay = droidcam.host_preview_command(
            "/dev/video0", "ffplay", "/usr/bin/ffplay"
        )
        self.assertEqual(ffplay[:5], ["/usr/bin/ffplay", "-hide_banner", "-loglevel", "error", "-f"])
        self.assertEqual(ffplay[5], "v4l2")
        self.assertIn("-window_title", ffplay)
        self.assertEqual(
            droidcam.preview_stdin_command("mpv", "/usr/bin/mpv")[-1], "-"
        )
        self.assertIn("pipe:0", droidcam.preview_stdin_command("ffplay"))
        record = droidcam.host_record_command(
            "/dev/video0", "/tmp/cam.mp4", "/usr/bin/ffmpeg"
        )
        self.assertEqual(record[0], "/usr/bin/ffmpeg")
        self.assertIn("libx264", record)
        self.assertIn("yuv420p", record)
        self.assertEqual(record[-1], "/tmp/cam.mp4")
        combined = droidcam.host_combined_command(
            "/dev/video0", "/tmp/cam:1|2.mp4", "/usr/bin/ffmpeg"
        )
        self.assertIn("tee", combined)
        self.assertIn(
            r"[f=mpegts]pipe:1|[f=mp4:movflags=+faststart]/tmp/cam\:1\|2.mp4",
            combined,
        )

    def test_rotation_filters_and_commands(self) -> None:
        self.assertEqual(droidcam.normalize_rotation("90"), 90)
        self.assertEqual(droidcam.normalize_rotation(360), 0)
        self.assertEqual(droidcam.normalize_rotation("bad"), 0)
        self.assertEqual(droidcam.rotation_filter(0), "")
        self.assertEqual(droidcam.rotation_filter(90), "transpose=1")
        self.assertEqual(droidcam.rotation_filter(180), "hflip,vflip")
        self.assertEqual(droidcam.rotation_filter(270), "transpose=2")

        mpv = droidcam.host_preview_command(
            "/dev/video0", "mpv", "/usr/bin/mpv", 90
        )
        self.assertIn("--video-rotate=90", mpv)
        self.assertEqual(mpv[-1], "av://v4l2:/dev/video0")
        self.assertNotIn(
            "--video-rotate=0",
            droidcam.host_preview_command("/dev/video0", "mpv", "/usr/bin/mpv"),
        )
        ffplay = droidcam.host_preview_command(
            "/dev/video0", "ffplay", "/usr/bin/ffplay", 270
        )
        self.assertEqual(
            ffplay[ffplay.index("-vf") + 1], "transpose=2"
        )
        record = droidcam.host_record_command(
            "/dev/video0", "/tmp/cam.mp4", "/usr/bin/ffmpeg", 90
        )
        self.assertEqual(record[record.index("-vf") + 1], "transpose=1")
        combined = droidcam.host_combined_command(
            "/dev/video0", "/tmp/cam.mp4", "/usr/bin/ffmpeg", 180
        )
        self.assertEqual(
            combined[combined.index("-vf") + 1], "hflip,vflip"
        )
        self.assertNotIn(
            "-vf",
            droidcam.host_record_command(
                "/dev/video0", "/tmp/cam.mp4", "/usr/bin/ffmpeg"
            ),
        )

    def test_terminate_process_group(self) -> None:
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            start_new_session=True,
        )
        droidcam.terminate_process_group(proc, 15)
        self.assertIsNotNone(proc.wait(timeout=5))


class DroidCamSchemaTests(unittest.TestCase):
    def test_defaults_include_droidcam(self) -> None:
        self.assertEqual(
            DEFAULT_DROIDCAM,
            {
                "mode": "wifi",
                "ip": "",
                "port": 4747,
                "size": "",
                "device": "",
                "record_dir": "~/Videos/Peel",
                "rotation": 0,
                "listen_preview": True,
                "listen_record": False,
            },
        )
        settings = sanitize(copy.deepcopy(DEFAULTS))
        self.assertEqual(settings["droidcam"], DEFAULT_DROIDCAM)

    def test_sanitize_droidcam_validates_and_keeps_valid_values(self) -> None:
        valid = {
            "mode": "adb",
            "ip": "10.0.0.5",
            "port": 5555,
            "size": "1280x720",
            "device": "/dev/video5",
            "record_dir": "/tmp/cam",
            "rotation": 270,
            "listen_preview": False,
            "listen_record": True,
        }
        self.assertEqual(_sanitize_droidcam(valid), valid)
        cleaned = _sanitize_droidcam(
            {
                "mode": "usb",
                "ip": "1.2.3.4 bad",
                "port": "not-a-number",
                "size": "huge",
                "device": "/dev/sda",
                "record_dir": "",
                "rotation": 45,
                "listen_preview": 0,
                "listen_record": "yes",
            }
        )
        self.assertEqual(
            cleaned,
            {
                "mode": "wifi",
                "ip": "",
                "port": 4747,
                "size": "",
                "device": "",
                "record_dir": "~/Videos/Peel",
                "rotation": 0,
                "listen_preview": False,
                "listen_record": True,
            },
        )
        self.assertEqual(_sanitize_droidcam({"rotation": 90})["rotation"], 90)
        self.assertEqual(_sanitize_droidcam({"rotation": 180})["rotation"], 180)
        self.assertEqual(_sanitize_droidcam({"rotation": 360})["rotation"], 0)
        clamped = _sanitize_droidcam({"port": 99999})
        self.assertEqual(clamped["port"], 65535)
        self.assertEqual(
            _sanitize_droidcam({"port": 0})["port"], 1
        )
        self.assertEqual(
            sanitize({"droidcam": None})["droidcam"], DEFAULT_DROIDCAM
        )

    def test_sanitize_roundtrips_through_json(self) -> None:
        settings = sanitize(
            {"version": 4, "droidcam": {"mode": "wifi", "ip": "192.168.1.15"}}
        )
        loaded = json.loads(json.dumps(settings))
        self.assertEqual(loaded["droidcam"]["ip"], "192.168.1.15")
        self.assertEqual(loaded["droidcam"]["port"], 4747)
        self.assertEqual(sanitize(loaded)["droidcam"], loaded["droidcam"])


if __name__ == "__main__":
    unittest.main()
