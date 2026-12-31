"""Tests for read-only hardware health checks and periodic reports."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from peel import hardware_report
from peelgen import hardware


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_hardware_root(root: Path) -> tuple[Path, Path]:
    sysfs = root / "sys"
    proc = root / "proc"
    _write(sysfs / "class/hwmon/hwmon0/name", "k10temp\n")
    _write(sysfs / "class/hwmon/hwmon0/temp1_label", "Tctl\n")
    _write(sysfs / "class/hwmon/hwmon0/temp1_input", "58000\n")
    _write(sysfs / "class/hwmon/hwmon1/name", "nvme\n")
    _write(sysfs / "class/hwmon/hwmon1/temp1_label", "Composite\n")
    _write(sysfs / "class/hwmon/hwmon1/temp1_input", "47000\n")
    _write(sysfs / "class/hwmon/hwmon2/name", "hp\n")
    _write(sysfs / "class/hwmon/hwmon2/fan1_input", "1200\n")
    _write(sysfs / "class/power_supply/BAT0/type", "Battery\n")
    _write(sysfs / "class/power_supply/BAT0/status", "Discharging\n")
    _write(sysfs / "class/power_supply/BAT0/cycle_count", "25\n")
    _write(sysfs / "class/power_supply/BAT0/energy_full", "40000000\n")
    _write(sysfs / "class/power_supply/BAT0/energy_full_design", "50000000\n")
    _write(sysfs / "class/block/nvme0n1/device/model", "Test NVMe\n")
    _write(sysfs / "class/block/nvme0n1/device/vendor", "ACME\n")
    _write(sysfs / "class/block/nvme0n1p1/partition", "1\n")
    _write(sysfs / "class/block/zram0/device/model", "zram\n")
    _write(
        proc / "meminfo",
        "MemTotal:       16000000 kB\n"
        "MemAvailable:    8000000 kB\n"
        "SwapTotal:       4000000 kB\n"
        "SwapFree:        3000000 kB\n",
    )
    return sysfs, proc


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class HardwareCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.sysfs, self.proc = _make_hardware_root(self.root)

    def test_module_imports_without_gtk_or_pillow(self) -> None:
        repo = Path(__file__).resolve().parent.parent
        environment = os.environ.copy()
        current = environment.get("PYTHONPATH", "")
        environment["PYTHONPATH"] = str(repo) + (
            os.pathsep + current if current else ""
        )
        code = (
            "import sys\n"
            "sys.modules['gi'] = None\n"
            "sys.modules['PIL'] = None\n"
            "import peelgen.hardware\n"
            "import peel.hardware_report\n"
            "print('ok')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=30,
            env=environment,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ok")

    def test_healthy_hardware_fixture_is_deterministic(self) -> None:
        smart = {
            "smart_status": {"passed": True},
            "temperature": {"current": 44},
            "nvme_smart_health_information_log": {
                "percentage_used": 3,
                "media_errors": 0,
                "critical_warning": 0,
                "unsafe_shutdowns": 4,
                "power_on_hours": 1234,
            },
        }

        def runner(command, timeout=6.0):
            if command[0].endswith("smartctl"):
                return _completed(json.dumps(smart))
            raise AssertionError(command)

        checks = hardware.run_checks(
            sysfs=self.sysfs,
            proc=self.proc,
            which=lambda name: "/usr/bin/smartctl",
            runner=runner,
        )
        self.assertEqual(
            [check.id for check in checks],
            [
                "hardware.temperatures",
                "hardware.storage",
                "hardware.battery",
                "hardware.fans",
                "hardware.memory",
            ],
        )
        by_id = {check.id: check for check in checks}
        self.assertEqual(by_id["hardware.temperatures"].status, "ok")
        self.assertIn("58°C", by_id["hardware.temperatures"].summary)
        self.assertEqual(by_id["hardware.storage"].status, "ok")
        self.assertIn("nvme0n1", by_id["hardware.storage"].detail)
        self.assertNotIn("zram0", by_id["hardware.storage"].detail)
        self.assertEqual(by_id["hardware.battery"].status, "ok")
        self.assertIn("BAT0 health 80%", by_id["hardware.battery"].summary)
        self.assertEqual(by_id["hardware.fans"].status, "ok")
        self.assertIn("1200 RPM", by_id["hardware.fans"].detail)
        self.assertEqual(by_id["hardware.memory"].status, "ok")
        self.assertEqual(hardware.overall_status(checks), "ok")
        summary = hardware.summarize(checks)
        self.assertEqual(summary["total"], 5)
        self.assertEqual(summary["ok"], 5)
        self.assertEqual(
            hardware.summarize(
                hardware.run_checks(
                    sysfs=self.sysfs,
                    proc=self.proc,
                    which=lambda name: "/usr/bin/smartctl",
                    runner=runner,
                )
            ),
            summary,
        )

    def test_temperature_thresholds_and_fallback_thermal_zone(self) -> None:
        _write(
            self.sysfs / "class/hwmon/hwmon0/temp1_input",
            "91000\n",
        )
        checks = {
            check.id: check
            for check in hardware.run_checks(
                sysfs=self.sysfs,
                proc=self.proc,
                which=lambda name: None,
                runner=None,
            )
        }
        self.assertEqual(checks["hardware.temperatures"].status, "warn")
        _write(
            self.sysfs / "class/hwmon/hwmon0/temp1_input",
            "101000\n",
        )
        checks = {
            check.id: check
            for check in hardware.run_checks(
                sysfs=self.sysfs,
                proc=self.proc,
                which=lambda name: None,
                runner=None,
            )
        }
        self.assertEqual(checks["hardware.temperatures"].status, "error")

        empty_root = self.root / "empty"
        _write(empty_root / "sys/class/thermal/thermal_zone0/type", "acpitz\n")
        _write(empty_root / "sys/class/thermal/thermal_zone0/temp", "45000\n")
        temp = hardware._temperature_check(empty_root / "sys")
        self.assertEqual(temp.status, "ok")
        self.assertIn("45°C", temp.summary)

        missing = hardware._temperature_check(empty_root / "missing")
        self.assertEqual(missing.status, "unknown")

    def test_battery_missing_and_charge_based_health(self) -> None:
        empty = hardware._battery_check(self.root / "empty-sys")
        self.assertEqual(empty.status, "ok")
        self.assertIn("No battery", empty.summary)

        charge_root = self.root / "charge-sys"
        _write(
            charge_root / "class/power_supply/BAT1/type",
            "Battery\n",
        )
        _write(
            charge_root / "class/power_supply/BAT1/charge_full",
            "2500000\n",
        )
        _write(
            charge_root / "class/power_supply/BAT1/charge_full_design",
            "5000000\n",
        )
        check = hardware._battery_check(charge_root)
        self.assertEqual(check.status, "error")
        self.assertIn("BAT1 health 50%", check.summary)
        self.assertIn("2500 mAh / 5000 mAh", check.detail)

    def test_storage_without_smartctl_reports_install_command(self) -> None:
        check = hardware._storage_check(
            self.sysfs, which=lambda name: None, runner=None
        )
        self.assertEqual(check.status, "warn")
        self.assertIn(
            "sudo pacman -S --needed smartmontools", check.command
        )
        self.assertIn("nvme0n1", check.detail)

    def test_storage_sudo_password_error_reports_admin_required(self) -> None:
        def runner(command, timeout=6.0):
            return _completed(
                "", "sudo: a password is required\n", returncode=1
            )

        check = hardware._storage_check(
            self.sysfs,
            which=lambda name: "/usr/bin/smartctl",
            runner=runner,
        )
        self.assertEqual(check.status, "unknown")
        self.assertIn("administrator access", check.summary)
        self.assertIn("Run: sudo smartctl", check.detail)

    def test_sudo_smartctl_runner_wraps_commands_and_handles_errors(self) -> None:
        completed = _completed("{}")
        with mock.patch.object(
            hardware.subprocess, "run", return_value=completed
        ) as run:
            runner = hardware.sudo_smartctl_runner("/usr/bin/sudo")
            result = runner(
                ["/usr/bin/smartctl", "-H", "-j", "/dev/sda"], timeout=4.0
            )
        self.assertIs(result, completed)
        run.assert_called_once_with(
            [
                "/usr/bin/sudo",
                "-n",
                "--",
                "/usr/bin/smartctl",
                "-H",
                "-j",
                "/dev/sda",
            ],
            capture_output=True,
            text=True,
            timeout=4.0,
        )
        with mock.patch.object(
            hardware.subprocess, "run", side_effect=OSError("missing")
        ):
            self.assertIsNone(runner(["/usr/bin/smartctl"]))
        with self.assertRaises(ValueError):
            hardware.sudo_smartctl_runner("")

    def test_cached_sudo_runner_only_wraps_cached_credentials(self) -> None:
        with mock.patch.object(
            hardware.shutil, "which", return_value="/usr/bin/sudo"
        ), mock.patch.object(
            hardware.subprocess,
            "run",
            return_value=_completed(returncode=1),
        ) as run:
            self.assertIsNone(hardware.cached_sudo_runner())
        run.assert_called_once_with(
            ["/usr/bin/sudo", "-n", "-v"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        with mock.patch.object(
            hardware.shutil, "which", return_value=None
        ):
            self.assertIsNone(hardware.cached_sudo_runner())
        with mock.patch.object(
            hardware.subprocess, "run", side_effect=OSError("missing")
        ):
            with mock.patch.object(
                hardware.shutil, "which", return_value="/usr/bin/sudo"
            ):
                self.assertIsNone(hardware.cached_sudo_runner())
        with mock.patch.object(
            hardware.shutil, "which", return_value="/usr/bin/sudo"
        ), mock.patch.object(
            hardware.subprocess,
            "run",
            return_value=_completed(returncode=0),
        ):
            runner = hardware.cached_sudo_runner()
        self.assertIsNotNone(runner)
        with mock.patch.object(
            hardware.subprocess, "run", return_value=_completed("{}")
        ) as run:
            runner(["/usr/bin/smartctl"])
            self.assertEqual(
                run.call_args.args[0][:3],
                ["/usr/bin/sudo", "-n", "--"],
            )

    def test_storage_permission_denied_is_unknown_with_sudo_hint(self) -> None:
        def runner(command, timeout=6.0):
            payload = {
                "smartctl": {
                    "messages": [
                        {
                            "string": (
                                "Smartctl open device: /dev/nvme0n1 failed: "
                                "Permission denied"
                            ),
                            "severity": "error",
                        }
                    ]
                }
            }
            return _completed(json.dumps(payload))

        check = hardware._storage_check(
            self.sysfs,
            which=lambda name: "/usr/bin/smartctl",
            runner=runner,
        )
        self.assertEqual(check.status, "unknown")
        self.assertIn("administrator access", check.summary)
        self.assertEqual(check.command, "sudo smartctl -H /dev/nvme0n1")
        self.assertIn("Run: sudo smartctl -H /dev/nvme0n1", check.detail)

    def test_storage_smart_failure_and_attributes_warn(self) -> None:
        def failing(command, timeout=6.0):
            payload = {"smart_status": {"passed": False}}
            return _completed(json.dumps(payload))

        check = hardware._storage_check(
            self.sysfs,
            which=lambda name: "smartctl",
            runner=failing,
        )
        self.assertEqual(check.status, "error")
        self.assertIn("FAILED", check.summary)

        def warning(command, timeout=6.0):
            payload = {
                "smart_status": {"passed": True},
                "temperature": {"current": 75},
                "ata_smart_attributes": {
                    "table": [
                        {
                            "name": "Reallocated_Sector_Ct",
                            "raw": {"value": 2},
                        }
                    ]
                },
            }
            return _completed(json.dumps(payload))

        check = hardware._storage_check(
            self.sysfs,
            which=lambda name: "smartctl",
            runner=warning,
        )
        self.assertEqual(check.status, "warn")
        self.assertIn("75°C", check.summary)
        self.assertIn("Reallocated_Sector_Ct 2", check.detail)

    def test_storage_nvme_wear_and_media_errors(self) -> None:
        def runner(command, timeout=6.0):
            payload = {
                "smart_status": {"passed": True},
                "nvme_smart_health_information_log": {
                    "percentage_used": 82,
                    "media_errors": 0,
                },
            }
            return _completed(json.dumps(payload))

        check = hardware._storage_check(
            self.sysfs,
            which=lambda name: "smartctl",
            runner=runner,
        )
        self.assertEqual(check.status, "warn")
        self.assertIn("wear 82%", check.summary)

        def errors(command, timeout=6.0):
            payload = {
                "smart_status": {"passed": True},
                "nvme_smart_health_information_log": {
                    "percentage_used": 10,
                    "media_errors": 2,
                },
            }
            return _completed(json.dumps(payload))

        check = hardware._storage_check(
            self.sysfs,
            which=lambda name: "smartctl",
            runner=errors,
        )
        self.assertEqual(check.status, "error")
        self.assertIn("media errors 2", check.detail)

    def test_fan_and_memory_missing_or_low(self) -> None:
        empty_fan = hardware._fan_check(self.root / "empty-sys")
        self.assertEqual(empty_fan.status, "ok")
        self.assertIn("No fan sensors", empty_fan.summary)

        _write(
            self.proc / "meminfo",
            "MemTotal: 1000000 kB\nMemAvailable: 30000 kB\n",
        )
        memory = hardware._memory_check(self.proc)
        self.assertEqual(memory.status, "warn")
        self.assertIn("Swap: not configured", memory.detail)

        _write(
            self.proc / "meminfo",
            "MemTotal: 1000000 kB\nMemAvailable: 10000 kB\n",
        )
        memory = hardware._memory_check(self.proc)
        self.assertEqual(memory.status, "error")

        missing = hardware._memory_check(self.root / "missing-proc")
        self.assertEqual(missing.status, "unknown")

    def test_formatting_and_overall_helpers(self) -> None:
        checks = [
            hardware.HardwareCheck("a", "A", "ok", status="ok"),
            hardware.HardwareCheck("b", "B", "warn", status="warn"),
        ]
        self.assertEqual(hardware.overall_status(checks), "warn")
        self.assertEqual(hardware.overall_status([]), "ok")
        self.assertEqual(hardware._format_temp(58000 / 1000), "58°C")
        self.assertEqual(hardware._format_temp(58125 / 1000), "58.1°C")
        self.assertEqual(hardware._format_energy(40401000), "40.4 Wh")
        self.assertEqual(hardware._format_charge(3000000), "3000 mAh")
        self.assertEqual(hardware.report_interval_label(24), "Every 24 hours")
        self.assertEqual(hardware.report_interval_label(168), "Every 7 days")


class HardwareReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        self.checks = [
            hardware.HardwareCheck(
                "hardware.temperatures",
                "Temperatures",
                "Highest 58°C (k10temp Tctl)",
                "k10temp Tctl: 58°C",
                "ok",
            ),
            hardware.HardwareCheck(
                "hardware.storage",
                "Storage SMART health",
                "SMART requires administrator access",
                "nvme0n1 (ACME Test NVMe): permission denied",
                "unknown",
                "sudo smartctl -H /dev/nvme0n1",
            ),
        ]

    def test_write_report_saves_latest_and_prunes_old_reports(self) -> None:
        saved = hardware.write_report(
            self.checks, home=self.home, generated_at=1700000000
        )
        self.assertTrue(saved.json_path.exists())
        self.assertTrue(saved.text_path.exists())
        self.assertTrue(saved.latest_json.exists())
        self.assertTrue(saved.latest_text.exists())
        self.assertEqual(saved.json_path.parent, hardware.report_dir(self.home))
        payload = json.loads(saved.latest_json.read_text(encoding="utf-8"))
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["overall"], "unknown")
        self.assertEqual(payload["summary"]["total"], 2)
        self.assertEqual(payload["checks"][1]["command"], "sudo smartctl -H /dev/nvme0n1")
        report_text = saved.latest_text.read_text(encoding="utf-8")
        self.assertIn("Peel hardware health report", report_text)
        self.assertIn("[unknown] Storage SMART health", report_text)
        self.assertIn("Command: sudo smartctl -H /dev/nvme0n1", report_text)
        latest = hardware.read_latest_report(self.home)
        self.assertIsNotNone(latest)
        self.assertEqual(latest["overall"], "unknown")

        same_time = hardware.write_report(
            self.checks, home=self.home, generated_at=1700000000
        )
        self.assertNotEqual(saved.json_path, same_time.json_path)
        self.assertIn("-2", same_time.json_path.name)

        for index in range(hardware.MAX_REPORTS + 5):
            hardware.write_report(
                self.checks,
                home=self.home,
                generated_at=1700000100 + index,
            )
        reports = sorted(hardware.report_dir(self.home).glob("report-*.json"))
        self.assertEqual(len(reports), hardware.MAX_REPORTS)

    def test_report_payload_and_format_are_stable(self) -> None:
        payload = hardware.report_payload(
            self.checks, generated_at=1700000000
        )
        self.assertEqual(payload["generated_at"], 1700000000)
        self.assertIn("generated_at_text", payload)
        text = hardware.format_report(self.checks, generated_at=1700000000)
        self.assertIn("Generated:", text)
        self.assertIn("Overall: Limited visibility", text)
        self.assertIn("1 ok, 0 warn, 0 error, 1 unknown", text)

    def test_report_preferences_defaults_validation_and_write(self) -> None:
        path = hardware.report_config_path(self.home)
        self.assertEqual(
            hardware.read_report_prefs(path),
            {
                "periodic_report": False,
                "report_interval_hours": 24,
                "notify_on_issues": True,
            },
        )
        _write(
            path,
            json.dumps(
                {
                    "periodic_report": True,
                    "report_interval_hours": 99,
                    "notify_on_issues": False,
                    "extra": "keep",
                }
            ),
        )
        prefs = hardware.read_report_prefs(path)
        self.assertTrue(prefs["periodic_report"])
        self.assertEqual(prefs["report_interval_hours"], 24)
        self.assertFalse(prefs["notify_on_issues"])

        hardware.write_report_prefs(
            path,
            enabled=True,
            interval_hours=72,
            notify_on_issues=True,
        )
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(stored["extra"], "keep")
        self.assertEqual(stored["report_interval_hours"], 72)
        self.assertTrue(stored["notify_on_issues"])
        with self.assertRaises(ValueError):
            hardware.write_report_prefs(
                path, enabled=True, interval_hours=5, notify_on_issues=True
            )

    def test_report_units_and_configure_with_fake_systemctl(self) -> None:
        service = hardware.report_service_text()
        self.assertIn("ExecStart=/usr/bin/python3 -m peel.hardware_report", service)
        self.assertIn("WorkingDirectory=%h/.config/peel-settings", service)
        timer = hardware.report_timer_text(12)
        self.assertIn("OnUnitActiveSec=12h", timer)
        self.assertIn("OnBootSec=15min", timer)
        with self.assertRaises(ValueError):
            hardware.report_timer_text(7)

        bin_dir = self.home / "bin"
        log_path = self.home / "systemctl.log"
        systemctl = bin_dir / "systemctl"
        _write(
            systemctl,
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$*\" >> {log_path}\n"
            "if [ \"$1\" = \"--user\" ] && [ \"$2\" = \"show\" ]; then\n"
            "  printf 'LoadState=loaded\\nActiveState=active\\n'\n"
            "  printf 'UnitFileState=enabled\\n'\n"
            "  printf 'NextElapseUSecRealtime=Thu 2026-12-31 12:00:00 UTC\\n'\n"
            "  printf 'LastTriggerUSec=Thu 2026-12-31 00:00:00 UTC\\n'\n"
            "fi\n"
            "exit 0\n",
        )
        systemctl.chmod(0o755)
        result = hardware.configure_report(
            self.home,
            enabled=True,
            interval_hours=12,
            notify_on_issues=False,
            systemctl_path=str(systemctl),
        )
        self.assertTrue(result.ok, result.message)
        service_path, timer_path = hardware.report_unit_paths(self.home)
        self.assertTrue(service_path.exists())
        self.assertTrue(timer_path.exists())
        self.assertIn("OnUnitActiveSec=12h", timer_path.read_text(encoding="utf-8"))
        prefs = hardware.read_report_prefs(
            hardware.report_config_path(self.home)
        )
        self.assertTrue(prefs["periodic_report"])
        self.assertEqual(prefs["report_interval_hours"], 12)
        self.assertFalse(prefs["notify_on_issues"])
        calls = log_path.read_text(encoding="utf-8").splitlines()
        self.assertIn("--user daemon-reload", calls)
        self.assertIn("--user enable --now peel-hardware-report.timer", calls)
        self.assertIn("--user restart peel-hardware-report.timer", calls)

        status = hardware.collect_report_status(
            self.home, systemctl_path=str(systemctl)
        )
        self.assertTrue(status.enabled)
        self.assertTrue(status.timer_active)
        self.assertTrue(status.timer_enabled)
        self.assertEqual(status.next_run, "2026-12-31 12:00 UTC")
        self.assertEqual(status.last_run, "2026-12-31 00:00 UTC")
        self.assertEqual(status.error, "")

        disabled = hardware.configure_report(
            self.home,
            enabled=False,
            interval_hours=12,
            notify_on_issues=False,
            systemctl_path=str(systemctl),
        )
        self.assertTrue(disabled.ok, disabled.message)
        self.assertFalse(service_path.exists())
        self.assertFalse(timer_path.exists())
        self.assertIn(
            "--user disable --now peel-hardware-report.timer",
            log_path.read_text(encoding="utf-8").splitlines(),
        )
        prefs = hardware.read_report_prefs(
            hardware.report_config_path(self.home)
        )
        self.assertFalse(prefs["periodic_report"])

    def test_configure_report_rejects_invalid_interval(self) -> None:
        result = hardware.configure_report(
            self.home, enabled=True, interval_hours=3
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Invalid", result.message)

    def test_collect_report_status_without_systemctl(self) -> None:
        status = hardware.collect_report_status(
            self.home, systemctl_path=""
        )
        self.assertTrue(status.error)
        self.assertFalse(status.timer_active)

    def test_hardware_page_worker_prompts_only_for_explicit_auth(self) -> None:
        try:
            from peelui.pages import hardware as hardware_page
        except Exception as exc:  # noqa: BLE001 - optional GTK test
            self.skipTest(f"GTK unavailable: {exc}")
        page = object.__new__(hardware_page.HardwarePageMixin)
        fake_runner = object()
        checks = list(self.checks)
        with mock.patch.object(
            hardware_page.hardware,
            "cached_sudo_runner",
            return_value=fake_runner,
        ) as cached, mock.patch.object(
            hardware_page.hardware, "run_checks", return_value=checks
        ) as run, mock.patch.object(
            hardware_page.GLib, "idle_add"
        ) as idle:
            page._prepare_hardware_runner = mock.Mock(
                side_effect=AssertionError("unexpected password prompt")
            )
            hardware_page.HardwarePageMixin._hardware_checks_worker(
                page, 1, False
            )
        cached.assert_called_once_with()
        run.assert_called_once_with(runner=fake_runner)
        page._prepare_hardware_runner.assert_not_called()
        idle.assert_called_once()
        self.assertEqual(
            idle.call_args.args[1:], (1, checks, "", "")
        )

        auth_runner = object()
        with mock.patch.object(
            hardware_page.hardware, "cached_sudo_runner"
        ) as cached, mock.patch.object(
            hardware_page.hardware, "run_checks", return_value=checks
        ) as run, mock.patch.object(
            hardware_page.GLib, "idle_add"
        ) as idle:
            page._prepare_hardware_runner = mock.Mock(
                return_value=(auth_runner, "")
            )
            hardware_page.HardwarePageMixin._hardware_checks_worker(
                page, 2, True
            )
        page._prepare_hardware_runner.assert_called_once_with(2)
        cached.assert_not_called()
        run.assert_called_once_with(runner=auth_runner)
        idle.assert_called_once()
        self.assertEqual(
            idle.call_args.args[1:], (2, checks, "", "")
        )

    def test_interactive_runner_reuses_shared_askpass_flow(self) -> None:
        which = {
            "smartctl": "/usr/bin/smartctl",
            "sudo": "/usr/bin/sudo",
        }
        fake_runner = object()
        ok = mock.Mock(ok=True, message="Administrator credentials cached")
        with mock.patch.object(
            hardware_report.shutil, "which", side_effect=which.get
        ), mock.patch(
            "peelui.packages.find_askpass_tool",
            return_value=("peel", "/home/ahmed/.local/bin/peel"),
        ), mock.patch(
            "peelui.packages.authenticate_sudo", return_value=ok
        ) as auth, mock.patch.object(
            hardware_report.hardware,
            "sudo_smartctl_runner",
            return_value=fake_runner,
        ) as runner:
            lines: list[str] = []
            selected, error = hardware_report.interactive_sudo_runner(
                on_output=lines.append
            )
        self.assertIs(selected, fake_runner)
        self.assertEqual(error, "")
        auth.assert_called_once_with(
            sudo_path="/usr/bin/sudo",
            askpass_tool="/home/ahmed/.local/bin/peel",
            on_output=lines.append,
        )
        runner.assert_called_once_with("/usr/bin/sudo")

        failed = mock.Mock(ok=False, message="Authentication cancelled")
        with mock.patch.object(
            hardware_report.shutil, "which", side_effect=which.get
        ), mock.patch(
            "peelui.packages.find_askpass_tool",
            return_value=("peel", "/home/ahmed/.local/bin/peel"),
        ), mock.patch(
            "peelui.packages.authenticate_sudo", return_value=failed
        ):
            selected, error = hardware_report.interactive_sudo_runner()
        self.assertIsNone(selected)
        self.assertEqual(error, "Authentication cancelled")

        with mock.patch.object(
            hardware_report.shutil, "which",
            side_effect={"smartctl": "/usr/bin/smartctl"}.get,
        ), mock.patch(
            "peelui.packages.find_askpass_tool"
        ) as find:
            self.assertEqual(
                hardware_report.interactive_sudo_runner(), (None, "")
            )
        find.assert_not_called()
        with mock.patch.object(
            hardware_report.shutil, "which",
            side_effect={"smartctl": "/usr/bin/smartctl", "sudo": "/usr/bin/sudo"}.get,
        ), mock.patch(
            "peelui.packages.find_askpass_tool", return_value=None
        ):
            self.assertEqual(
                hardware_report.interactive_sudo_runner(), (None, "")
            )

    def test_periodic_report_uses_cached_sudo_runner_when_available(self) -> None:
        fake_runner = object()
        with mock.patch.object(
            hardware_report,
            "parse_args",
            return_value=hardware_report.argparse.Namespace(
                force=True, dry_run=True, json=False
            ),
        ), mock.patch.object(
            hardware_report.hardware,
            "read_report_prefs",
            return_value={"periodic_report": True, "notify_on_issues": True},
        ), mock.patch.object(
            hardware_report.hardware,
            "cached_sudo_runner",
            return_value=fake_runner,
        ) as cached, mock.patch.object(
            hardware_report.hardware, "run_checks", return_value=self.checks
        ) as run_checks, mock.patch("sys.stdout"):
            self.assertEqual(hardware_report.main([]), 0)
        cached.assert_called_once_with()
        self.assertIs(run_checks.call_args.kwargs["runner"], fake_runner)

    def test_hardware_report_cli_dry_run_force_and_notification(self) -> None:
        disabled = {"periodic_report": False, "notify_on_issues": True}
        with mock.patch.object(
            hardware_report.hardware,
            "read_report_prefs",
            return_value=disabled,
        ), mock.patch.object(
            hardware_report.hardware, "run_checks", return_value=self.checks
        ):
            self.assertEqual(hardware_report.main([]), 0)

        captured: dict = {}

        def fake_run(command, **kwargs):
            captured["command"] = command
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(
            hardware_report,
            "parse_args",
            return_value=hardware_report.argparse.Namespace(
                force=True, dry_run=True, json=False
            ),
        ), mock.patch.object(
            hardware_report,
            "shutil",
            mock.Mock(which=mock.Mock(return_value=None)),
        ) as fake_shutil, mock.patch.object(
            hardware_report.hardware,
            "read_report_prefs",
            return_value={"periodic_report": True, "notify_on_issues": True},
        ), mock.patch.object(
            hardware_report.hardware, "run_checks", return_value=self.checks
        ), mock.patch.object(
            hardware_report,
            "subprocess",
            mock.Mock(run=fake_run),
        ) as fake_subprocess, mock.patch("sys.stdout") as stdout:
            self.assertEqual(hardware_report.main([]), 0)
            written = "".join(call.args[0] for call in stdout.write.call_args_list)
            self.assertIn("Peel hardware health report", written)
            self.assertEqual(captured, {})

        warn_check = hardware.HardwareCheck(
            "hardware.temperatures",
            "Temperatures",
            "k10temp at 92°C",
            "",
            "warn",
        )
        with mock.patch.object(
            hardware_report,
            "parse_args",
            return_value=hardware_report.argparse.Namespace(
                force=True, dry_run=False, json=False
            ),
        ), mock.patch.object(
            hardware_report.hardware,
            "read_report_prefs",
            return_value={"periodic_report": True, "notify_on_issues": True},
        ), mock.patch.object(
            hardware_report.hardware, "run_checks", return_value=[warn_check]
        ), mock.patch.object(
            hardware_report.hardware, "write_report"
        ) as write_report, mock.patch.object(
            hardware_report, "shutil"
        ) as fake_shutil, mock.patch.object(
            hardware_report, "subprocess"
        ) as fake_subprocess, mock.patch("sys.stdout"):
            saved = hardware.SavedReport(
                Path("/tmp/report.json"),
                Path("/tmp/report.txt"),
                Path("/tmp/latest.json"),
                Path("/tmp/latest.txt"),
            )
            write_report.return_value = saved
            fake_shutil.which.return_value = "/usr/bin/notify-send"
            fake_subprocess.run.return_value = subprocess.CompletedProcess(
                [], 0, "", ""
            )
            self.assertEqual(hardware_report.main([]), 0)
            command = fake_subprocess.run.call_args.args[0]
            self.assertIn("/usr/bin/notify-send", command)
            self.assertIn("Hardware health: warnings", command)
            body = "\n".join(str(part) for part in command)
            self.assertIn("Temperatures: k10temp at 92°C", body)
            self.assertIn("/tmp/report.txt", body)


if __name__ == "__main__":
    unittest.main()
