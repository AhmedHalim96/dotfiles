"""Read-only hardware health checks and periodic report helpers.

This module deliberately has no GTK/GI dependencies so the GTK Hardware page,
the periodic user timer and the test-suite can all share the same probes.
Every check uses standard Linux sysfs/procfs files or read-only ``smartctl -j``
JSON and reports ``ok``, ``warn``, ``error`` or ``unknown`` while tolerating
missing tools, permissions and virtual devices.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .hardware_model import (
    STATUS_LABELS,
    STATUS_ORDER,
    STATUSES,
    HardwareCheck,
    overall_status,
    summarize,
)

_SKIP_BLOCK_PREFIXES = (
    "loop",
    "ram",
    "zram",
    "dm-",
    "md",
    "sr",
    "fd",
    "nbd",
)


# ---------------------------------------------------------------------------
# Low-level readers and formatting helpers


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_int(path: Path) -> int | None:
    raw = _read_text(path)
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        try:
            return int(float(raw))
        except ValueError:
            return None


def _format_temp(value: float) -> str:
    rounded = round(float(value), 1)
    if abs(rounded - round(rounded)) < 0.05:
        return f"{int(round(rounded))}°C"
    return f"{rounded:.1f}°C"


def _format_energy(value: int) -> str:
    return f"{value / 1_000_000:.1f} Wh"


def _format_charge(value: int) -> str:
    return f"{value / 1000:.0f} mAh"


def _worst_status(statuses: list[str]) -> str:
    if not statuses:
        return "ok"
    return max(statuses, key=lambda status: STATUS_ORDER.get(status, 0))


def _sensor_index(path: Path) -> int:
    match = re.search(r"(\d+)", path.name)
    return int(match.group(1)) if match else 0


def _status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


# ---------------------------------------------------------------------------
# Hardware probes


def _temperature_check(sysfs: Path) -> HardwareCheck:
    sensors: list[tuple[str, float]] = []
    hwmon_root = sysfs / "class/hwmon"
    try:
        hwmon_dirs = sorted(
            (entry for entry in hwmon_root.iterdir() if entry.is_dir()),
            key=lambda path: (path.name, str(path)),
        )
    except OSError:
        hwmon_dirs = []
    for hwmon in hwmon_dirs:
        chip = _read_text(hwmon / "name") or hwmon.name
        inputs = sorted(hwmon.glob("temp*_input"), key=_sensor_index)
        for input_path in inputs:
            raw = _read_int(input_path)
            if raw is None:
                continue
            index = _sensor_index(input_path)
            label = _read_text(hwmon / f"temp{index}_label") or f"temp{index}"
            sensors.append((f"{chip} {label}".strip(), raw / 1000.0))

    if not sensors:
        thermal_root = sysfs / "class/thermal"
        try:
            zones = sorted(
                (entry for entry in thermal_root.iterdir() if entry.is_dir()),
                key=_sensor_index,
            )
        except OSError:
            zones = []
        for zone in zones:
            raw = _read_int(zone / "temp")
            if raw is None:
                continue
            label = _read_text(zone / "type") or zone.name
            sensors.append((label, raw / 1000.0))

    if not sensors:
        return HardwareCheck(
            "hardware.temperatures",
            "Temperatures",
            "No temperature sensors exposed",
            "No readable hwmon or thermal-zone temperature inputs were found.",
            "unknown",
        )

    hottest_name, hottest = max(sensors, key=lambda item: item[1])
    if hottest >= 100.0:
        status = "error"
    elif hottest >= 85.0:
        status = "warn"
    else:
        status = "ok"
    summary = (
        f"Highest {_format_temp(hottest)} ({hottest_name})"
        if status == "ok"
        else f"{hottest_name} at {_format_temp(hottest)}"
    )
    detail = "\n".join(
        f"{name}: {_format_temp(value)}"
        for name, value in sorted(sensors, key=lambda item: -item[1])
    )
    return HardwareCheck(
        "hardware.temperatures",
        "Temperatures",
        summary,
        detail,
        status,
    )


def _battery_check(sysfs: Path) -> HardwareCheck:
    root = sysfs / "class/power_supply"
    try:
        supplies = sorted(
            (entry for entry in root.iterdir() if entry.is_dir()),
            key=lambda path: path.name,
        )
    except OSError:
        supplies = []
    batteries = [
        entry for entry in supplies if _read_text(entry / "type") == "Battery"
    ]
    if not batteries:
        return HardwareCheck(
            "hardware.battery",
            "Battery health",
            "No battery detected",
            "No BAT* power supply is present (desktop or external power only).",
        )

    details: list[str] = []
    statuses: list[str] = []
    summaries: list[str] = []
    for entry in batteries:
        name = entry.name
        status_text = _read_text(entry / "status")
        cycles = _read_int(entry / "cycle_count")
        energy_full = _read_int(entry / "energy_full")
        energy_design = _read_int(entry / "energy_full_design")
        charge_full = _read_int(entry / "charge_full")
        charge_design = _read_int(entry / "charge_full_design")
        if energy_full and energy_design and energy_design > 0:
            full, design, formatter = energy_full, energy_design, _format_energy
            full_label, design_label = (
                formatter(energy_full),
                formatter(energy_design),
            )
        elif charge_full and charge_design and charge_design > 0:
            full, design, formatter = charge_full, charge_design, _format_charge
            full_label, design_label = (
                formatter(charge_full),
                formatter(charge_design),
            )
        else:
            full = design = 0
            full_label = design_label = ""

        if full and design:
            health = round(full / design * 100)
            if health < 60:
                status = "error"
            elif health < 80:
                status = "warn"
            else:
                status = "ok"
            statuses.append(status)
            parts = [f"{health}% health ({full_label} / {design_label})"]
            if cycles is not None:
                parts.append(f"{cycles} cycles")
            if status_text:
                parts.append(f"status {status_text}")
            summaries.append(f"{name} health {health}%")
            details.append(f"{name}: " + ", ".join(parts))
        else:
            status = "unknown"
            statuses.append(status)
            parts = ["health data unavailable"]
            if status_text:
                parts.append(f"status {status_text}")
            summaries.append(f"{name} health unavailable")
            details.append(f"{name}: " + ", ".join(parts))

    worst = _worst_status(statuses)
    return HardwareCheck(
        "hardware.battery",
        "Battery health",
        summaries[0] if len(summaries) == 1 else f"{worst_status_label(worst)} across {len(summaries)} batteries",
        "\n".join(details),
        worst,
    )


def worst_status_label(status: str) -> str:
    return {
        "ok": "Healthy",
        "warn": "Degraded",
        "error": "Poor health",
        "unknown": "Limited visibility",
    }.get(status, status)


def _fan_check(sysfs: Path) -> HardwareCheck:
    fans: list[tuple[str, int]] = []
    hwmon_root = sysfs / "class/hwmon"
    try:
        hwmon_dirs = sorted(
            (entry for entry in hwmon_root.iterdir() if entry.is_dir()),
            key=lambda path: (path.name, str(path)),
        )
    except OSError:
        hwmon_dirs = []
    for hwmon in hwmon_dirs:
        chip = _read_text(hwmon / "name") or hwmon.name
        for input_path in sorted(hwmon.glob("fan*_input"), key=_sensor_index):
            value = _read_int(input_path)
            if value is None:
                continue
            fans.append((f"{chip} {input_path.stem}", value))

    if not fans:
        return HardwareCheck(
            "hardware.fans",
            "Fans",
            "No fan sensors exposed",
            "No readable fan*_input sensors were found in hwmon.",
        )
    highest = max(value for _name, value in fans)
    summary = (
        f"{len(fans)} fan sensor{'s' if len(fans) != 1 else ''} · "
        f"highest {highest} RPM"
    )
    detail = "\n".join(f"{name}: {value} RPM" for name, value in fans)
    return HardwareCheck("hardware.fans", "Fans", summary, detail)


def _physical_disks(sysfs: Path) -> list[str]:
    root = sysfs / "class/block"
    try:
        entries = sorted(root.iterdir(), key=lambda path: path.name)
    except OSError:
        return []
    disks: list[str] = []
    for entry in entries:
        name = entry.name
        if name.startswith(_SKIP_BLOCK_PREFIXES):
            continue
        if (entry / "partition").exists():
            continue
        disks.append(name)
    return disks


def _disk_model(sysfs: Path, name: str) -> str:
    device = sysfs / "class/block" / name / "device"
    model = _read_text(device / "model")
    vendor = _read_text(device / "vendor")
    parts = [part for part in (vendor, model) if part]
    return " ".join(" ".join(parts).split()) or name


def _default_runner(
    command: list[str], timeout: float = 6.0
) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def sudo_smartctl_runner(
    sudo_path: str,
) -> Callable[..., subprocess.CompletedProcess | None]:
    """Return a smartctl runner that uses cached sudo credentials (``-n``)."""
    sudo = str(sudo_path or "").strip()
    if not sudo:
        raise ValueError("sudo path is required")

    def runner(
        command: list[str], timeout: float = 6.0
    ) -> subprocess.CompletedProcess | None:
        try:
            return subprocess.run(
                [sudo, "-n", "--", *command],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            return None

    return runner


def cached_sudo_runner(
    sudo_path: str | None = None,
) -> Callable[..., subprocess.CompletedProcess | None] | None:
    """Return a privileged smartctl runner only if sudo credentials are cached."""
    sudo = sudo_path or shutil.which("sudo")
    if not sudo:
        return None
    try:
        check = subprocess.run(
            [sudo, "-n", "-v"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if check.returncode != 0:
        return None
    return sudo_smartctl_runner(sudo)


def _smart_messages(payload: dict) -> list[str]:
    messages = (payload.get("smartctl") or {}).get("messages") or []
    result: list[str] = []
    if isinstance(messages, list):
        for message in messages:
            if isinstance(message, dict) and message.get("string"):
                result.append(str(message["string"]))
    return result


def _is_permission_error(text: str) -> bool:
    folded = text.lower()
    return (
        "permission denied" in folded
        or "operation not permitted" in folded
        or "access denied" in folded
        or "a password is required" in folded
        or "a terminal is required" in folded
        or "no askpass program specified" in folded
    )


def _parse_smart_disk(
    name: str, model: str, result: subprocess.CompletedProcess
) -> tuple[str, str, list[str]]:
    """Return ``(status, summary, detail_lines)`` for one disk."""
    payload: dict = {}
    stdout = (result.stdout or "").strip()
    if stdout:
        try:
            loaded = json.loads(stdout)
            if isinstance(loaded, dict):
                payload = loaded
        except (TypeError, ValueError):
            payload = {}
    messages = _smart_messages(payload)
    message_text = " ".join(messages)
    smart_status = payload.get("smart_status")
    if not isinstance(smart_status, dict):
        detail = [f"{name} ({model})"]
        if messages:
            detail.extend(messages)
        elif result.stderr.strip():
            detail.append(result.stderr.strip())
        else:
            detail.append(f"smartctl exited with status {result.returncode}")
        if _is_permission_error(message_text or result.stderr or stdout):
            detail.append(f"Run: sudo smartctl -H /dev/{name}")
            return (
                "unknown",
                "SMART requires administrator access",
                detail,
            )
        return ("unknown", "SMART data unavailable", detail)

    passed = bool(smart_status.get("passed"))
    status = "ok" if passed else "error"
    notes: list[str] = []
    summary_bits: list[str] = []
    if not passed:
        summary_bits.append("SMART health FAILED")

    temperature = payload.get("temperature")
    temp_value = None
    if isinstance(temperature, dict):
        raw_temp = temperature.get("current")
        if isinstance(raw_temp, (int, float)):
            temp_value = float(raw_temp)
    if temp_value is not None:
        summary_bits.append(_format_temp(temp_value))
        if temp_value >= 85:
            status = "error"
        elif temp_value >= 70 and status != "error":
            status = "warn"
        notes.append(f"temperature {_format_temp(temp_value)}")

    nvme = payload.get("nvme_smart_health_information_log")
    if isinstance(nvme, dict):
        percentage_used = nvme.get("percentage_used")
        if isinstance(percentage_used, int):
            notes.append(f"wear {percentage_used}% used")
            if percentage_used >= 95:
                status = "error"
            elif percentage_used >= 80 and status != "error":
                status = "warn"
            summary_bits.append(f"wear {percentage_used}%")
        media_errors = nvme.get("media_errors")
        if isinstance(media_errors, int):
            notes.append(f"media errors {media_errors}")
            if media_errors > 0:
                status = "error"
        critical = nvme.get("critical_warning")
        if isinstance(critical, int) and critical:
            notes.append(f"critical warning mask {critical}")
            status = "error"
        unsafe = nvme.get("unsafe_shutdowns")
        if isinstance(unsafe, int):
            notes.append(f"unsafe shutdowns {unsafe}")
        hours = nvme.get("power_on_hours")
        if isinstance(hours, int):
            notes.append(f"power-on hours {hours}")

    attributes = payload.get("ata_smart_attributes")
    table = attributes.get("table") if isinstance(attributes, dict) else None
    if isinstance(table, list):
        wanted = {
            "Reallocated_Sector_Ct",
            "Current_Pending_Sector",
            "Offline_Uncorrectable",
        }
        for item in table:
            if not isinstance(item, dict):
                continue
            attr_name = str(item.get("name") or "")
            if attr_name not in wanted:
                continue
            raw = item.get("raw")
            value = raw.get("value") if isinstance(raw, dict) else None
            if isinstance(value, int):
                notes.append(f"{attr_name} {value}")
                if value > 0 and status != "error":
                    status = "warn"

    state = {
        "ok": "healthy",
        "warn": "needs attention",
        "error": "FAILED",
        "unknown": "limited visibility",
    }[status]
    summary = f"{name}: {state}"
    if summary_bits:
        summary += " (" + ", ".join(summary_bits) + ")"
    detail = [f"{name} ({model}): {', '.join(notes) if notes else state}"]
    if messages:
        detail.extend(messages)
    return status, summary, detail


def _storage_check(
    sysfs: Path,
    *,
    which: Callable[[str], str | None] = shutil.which,
    runner: Callable[..., subprocess.CompletedProcess | None] | None = None,
) -> HardwareCheck:
    disks = _physical_disks(sysfs)
    if not disks:
        return HardwareCheck(
            "hardware.storage",
            "Storage SMART health",
            "No physical block devices found",
            "No disk devices were found under /sys/class/block.",
            "unknown",
        )
    smartctl = which("smartctl")
    if not smartctl:
        detail = ["Physical drives:"] + [
            f"  - {name} ({_disk_model(sysfs, name)})" for name in disks
        ]
        detail.append("Install smartmontools to read SMART health.")
        return HardwareCheck(
            "hardware.storage",
            "Storage SMART health",
            "smartmontools is not installed",
            "\n".join(detail),
            "warn",
            "sudo pacman -S --needed smartmontools",
        )

    run = runner or _default_runner
    statuses: list[str] = []
    summaries: list[str] = []
    details: list[str] = []
    for name in disks:
        model = _disk_model(sysfs, name)
        device = f"/dev/{name}"
        result = run([smartctl, "-H", "-j", device], timeout=6.0)
        if result is None:
            statuses.append("unknown")
            summaries.append(f"{name}: smartctl did not respond")
            details.append(f"{name} ({model}): smartctl did not respond or timed out")
            continue
        status, summary, lines = _parse_smart_disk(name, model, result)
        statuses.append(status)
        summaries.append(summary)
        details.extend(lines)

    worst = _worst_status(statuses)
    if worst == "ok":
        summary = (
            "1 drive healthy"
            if len(summaries) == 1
            else f"{len(summaries)} drives healthy"
        )
    elif worst == "unknown" and all(item == "unknown" for item in statuses):
        if any("administrator access" in item for item in summaries):
            summary = "SMART requires administrator access"
        else:
            summary = "SMART health unavailable"
    elif worst == "unknown":
        unknown_count = statuses.count("unknown")
        summary = (
            f"SMART health limited for {unknown_count} "
            f"drive{'s' if unknown_count != 1 else ''}"
        )
    elif len(summaries) == 1:
        summary = summaries[0]
    else:
        bad = sum(1 for item in statuses if item in ("warn", "error"))
        summary = f"{bad} of {len(statuses)} drives need attention"
    command = ""
    if worst == "unknown":
        command = f"sudo smartctl -H /dev/{disks[0]}"
    return HardwareCheck(
        "hardware.storage",
        "Storage SMART health",
        summary,
        "\n".join(details),
        worst,
        command,
    )


def _memory_check(proc: Path) -> HardwareCheck:
    meminfo: dict[str, int] = {}
    try:
        lines = (proc / "meminfo").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        parts = value.split()
        if not parts:
            continue
        try:
            meminfo[key.strip()] = int(parts[0]) * 1024
        except ValueError:
            continue
    total = meminfo.get("MemTotal")
    if not total or total <= 0:
        return HardwareCheck(
            "hardware.memory",
            "Memory",
            "Memory information unavailable",
            f"Could not read MemTotal from {proc / 'meminfo'}.",
            "unknown",
        )
    available = meminfo.get("MemAvailable")
    if available is None:
        available = (
            meminfo.get("MemFree", 0)
            + meminfo.get("Buffers", 0)
            + meminfo.get("Cached", 0)
        )
    available = max(0, min(total, available))
    used = total - available
    available_ratio = available / total
    if available_ratio < 0.02:
        status = "error"
    elif available_ratio < 0.05:
        status = "warn"
    else:
        status = "ok"
    def gib(value: int) -> str:
        return f"{value / (1024 ** 3):.1f} GiB"
    summary = f"{gib(used)} of {gib(total)} used ({gib(available)} available)"
    swap_total = meminfo.get("SwapTotal", 0)
    swap_free = meminfo.get("SwapFree", 0)
    detail_lines = [
        f"Total: {gib(total)}",
        f"Used: {gib(used)}",
        f"Available: {gib(available)}",
    ]
    if swap_total:
        swap_used = max(0, swap_total - swap_free)
        detail_lines.append(
            f"Swap: {gib(swap_used)} of {gib(swap_total)} used"
        )
    else:
        detail_lines.append("Swap: not configured")
    return HardwareCheck(
        "hardware.memory",
        "Memory",
        summary,
        "\n".join(detail_lines),
        status,
    )


def run_checks(
    *,
    sysfs: Path | str = Path("/sys"),
    proc: Path | str = Path("/proc"),
    which: Callable[[str], str | None] = shutil.which,
    runner: Callable[..., subprocess.CompletedProcess | None] | None = None,
) -> list[HardwareCheck]:
    """Run all read-only hardware checks in a stable order."""
    sysfs_path = Path(sysfs)
    proc_path = Path(proc)
    return [
        _temperature_check(sysfs_path),
        _storage_check(sysfs_path, which=which, runner=runner),
        _battery_check(sysfs_path),
        _fan_check(sysfs_path),
        _memory_check(proc_path),
    ]


# Report helpers live in a separate module; re-exported here for existing callers.
from .hardware_reports import (  # noqa: E402
    DEFAULT_REPORT_INTERVAL,
    DEFAULT_REPORT_PREFS,
    MAX_REPORTS,
    REPORT_INTERVAL_LABELS,
    REPORT_INTERVALS,
    REPORT_SERVICE,
    REPORT_TIMER,
    ReportActionResult,
    ReportStatus,
    SavedReport,
    collect_report_status,
    configure_report,
    format_report,
    format_systemd_time,
    latest_report_paths,
    read_latest_report,
    read_report_prefs,
    report_config_path,
    report_dir,
    report_interval_label,
    report_payload,
    report_service_text,
    report_timer_text,
    report_unit_paths,
    remove_report_units,
    write_report,
    write_report_prefs,
    write_report_units,
)


__all__ = [
    "DEFAULT_REPORT_INTERVAL",
    "DEFAULT_REPORT_PREFS",
    "HardwareCheck",
    "MAX_REPORTS",
    "REPORT_INTERVALS",
    "REPORT_INTERVAL_LABELS",
    "REPORT_SERVICE",
    "REPORT_TIMER",
    "ReportActionResult",
    "ReportStatus",
    "SavedReport",
    "STATUSES",
    "STATUS_LABELS",
    "collect_report_status",
    "configure_report",
    "format_report",
    "format_systemd_time",
    "latest_report_paths",
    "overall_status",
    "read_latest_report",
    "read_report_prefs",
    "report_config_path",
    "report_dir",
    "report_interval_label",
    "report_payload",
    "report_service_text",
    "report_timer_text",
    "report_unit_paths",
    "remove_report_units",
    "run_checks",
    "summarize",
    "write_report",
    "write_report_prefs",
    "write_report_units",
]
