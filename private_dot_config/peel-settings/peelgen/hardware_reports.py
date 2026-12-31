"""Report rendering, persistence and periodic timer helpers for hardware checks."""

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

from .hardware_model import (
    STATUS_LABELS,
    HardwareCheck,
    overall_status,
    summarize,
)

REPORT_INTERVALS = (6, 12, 24, 72, 168)
DEFAULT_REPORT_INTERVAL = 24
REPORT_SERVICE = "peel-hardware-report.service"
REPORT_TIMER = "peel-hardware-report.timer"
DEFAULT_REPORT_PREFS = {
    "periodic_report": False,
    "report_interval_hours": DEFAULT_REPORT_INTERVAL,
    "notify_on_issues": True,
}
REPORT_INTERVAL_LABELS = {
    6: "Every 6 hours",
    12: "Every 12 hours",
    24: "Every 24 hours",
    72: "Every 3 days",
    168: "Every 7 days",
}
MAX_REPORTS = 30


def _status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


@dataclass(frozen=True)
class ReportStatus:
    enabled: bool
    interval_hours: int
    notify_on_issues: bool
    timer_active: bool
    timer_enabled: bool
    next_run: str
    last_run: str
    error: str


@dataclass(frozen=True)
class ReportActionResult:
    ok: bool
    returncode: int
    message: str


@dataclass(frozen=True)
class SavedReport:
    json_path: Path
    text_path: Path
    latest_json: Path
    latest_text: Path

# ---------------------------------------------------------------------------
# Report rendering, persistence and periodic report units


def report_dir(home: Path | str | None = None) -> Path:
    base = Path.home() if home is None else Path(home)
    return base / ".local/state/peel/hardware-reports"


def latest_report_paths(
    home: Path | str | None = None,
) -> tuple[Path, Path]:
    base = report_dir(home)
    return base / "latest.json", base / "latest.txt"


def _format_timestamp(timestamp: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(timestamp))


def report_payload(
    checks: list[HardwareCheck], *, generated_at: float | None = None
) -> dict:
    timestamp = time.time() if generated_at is None else float(generated_at)
    summary = summarize(checks)
    return {
        "version": 1,
        "generated_at": int(timestamp),
        "generated_at_text": _format_timestamp(timestamp),
        "overall": overall_status(checks),
        "summary": summary,
        "checks": [check.to_dict() for check in checks],
    }


def format_report(
    checks: list[HardwareCheck], *, generated_at: float | None = None
) -> str:
    timestamp = time.time() if generated_at is None else float(generated_at)
    summary = summarize(checks)
    overall = overall_status(checks)
    lines = [
        "Peel hardware health report",
        f"Generated: {_format_timestamp(timestamp)}",
        f"Overall: {_status_label(overall)} "
        f"({summary['ok']} ok, {summary['warn']} warn, "
        f"{summary['error']} error, {summary['unknown']} unknown)",
        "",
    ]
    for check in checks:
        lines.append(f"[{check.status}] {check.title} — {check.summary}")
        for line in check.detail.splitlines():
            lines.append(f"    {line}")
        if check.command:
            lines.append(f"    Command: {check.command}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _atomic_write_text(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}."
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write_report(
    checks: list[HardwareCheck],
    home: Path | str | None = None,
    *,
    generated_at: float | None = None,
) -> SavedReport:
    """Write timestamped text/JSON reports plus latest copies and prune old ones."""
    timestamp = time.time() if generated_at is None else float(generated_at)
    directory = report_dir(home)
    directory.mkdir(parents=True, exist_ok=True)
    slug = time.strftime("%Y%m%d-%H%M%S", time.localtime(timestamp))
    stem = f"report-{slug}"
    counter = 1
    while (directory / f"{stem}.json").exists():
        counter += 1
        stem = f"report-{slug}-{counter}"
    json_path = directory / f"{stem}.json"
    text_path = directory / f"{stem}.txt"
    payload_text = (
        json.dumps(
            report_payload(checks, generated_at=timestamp),
            indent=2,
        )
        + "\n"
    )
    report_text = format_report(checks, generated_at=timestamp)
    _atomic_write_text(json_path, payload_text)
    _atomic_write_text(text_path, report_text)
    latest_json, latest_text = latest_report_paths(home)
    _atomic_write_text(latest_json, payload_text)
    _atomic_write_text(latest_text, report_text)

    stems = sorted(
        {
            path.name[: -len(path.suffix)]
            for path in directory.glob("report-*")
            if path.suffix in (".json", ".txt")
        }
    )
    keep = set(stems[-MAX_REPORTS:])
    for path in directory.glob("report-*"):
        if path.suffix not in (".json", ".txt"):
            continue
        if path.name[: -len(path.suffix)] not in keep:
            try:
                path.unlink()
            except OSError:
                pass
    return SavedReport(json_path, text_path, latest_json, latest_text)


def read_latest_report(home: Path | str | None = None) -> dict | None:
    latest_json, _latest_text = latest_report_paths(home)
    try:
        loaded = json.loads(latest_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


# ---- Periodic report preferences and systemd user timer -------------------


def report_config_path(home: Path | str | None = None) -> Path:
    base = Path.home() if home is None else Path(home)
    return base / ".config/peel/hardware.json"


def read_report_prefs(path: Path | str | None = None) -> dict:
    target = Path(path) if path is not None else report_config_path()
    prefs = dict(DEFAULT_REPORT_PREFS)
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return prefs
    if not isinstance(loaded, dict):
        return prefs
    if isinstance(loaded.get("periodic_report"), bool):
        prefs["periodic_report"] = loaded["periodic_report"]
    interval = loaded.get("report_interval_hours")
    if (
        isinstance(interval, int)
        and not isinstance(interval, bool)
        and interval in REPORT_INTERVALS
    ):
        prefs["report_interval_hours"] = interval
    if isinstance(loaded.get("notify_on_issues"), bool):
        prefs["notify_on_issues"] = loaded["notify_on_issues"]
    return prefs


def write_report_prefs(
    path: Path | str | None,
    *,
    enabled: bool,
    interval_hours: int,
    notify_on_issues: bool = True,
) -> Path:
    if interval_hours not in REPORT_INTERVALS:
        raise ValueError(f"invalid report interval: {interval_hours!r}")
    target = Path(path) if path is not None else report_config_path()
    existing: dict = {}
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            existing = loaded
    except (OSError, ValueError):
        pass
    existing["periodic_report"] = bool(enabled)
    existing["report_interval_hours"] = int(interval_hours)
    existing["notify_on_issues"] = bool(notify_on_issues)
    _atomic_write_text(
        target, json.dumps(existing, indent=2, sort_keys=True) + "\n"
    )
    return target


def report_unit_paths(
    home: Path | str | None = None,
) -> tuple[Path, Path]:
    base = Path.home() if home is None else Path(home)
    unit_dir = base / ".config/systemd/user"
    return unit_dir / REPORT_SERVICE, unit_dir / REPORT_TIMER


def report_service_text() -> str:
    return "\n".join(
        [
            "# Generated by Peel Settings",
            "# Do not edit by hand: your changes will be overwritten.",
            "[Unit]",
            "Description=Peel periodic hardware health report",
            "",
            "[Service]",
            "Type=oneshot",
            "WorkingDirectory=%h/.config/peel-settings",
            "ExecStart=/usr/bin/python3 -m peel.hardware_report",
            "Environment=PYTHONUNBUFFERED=1",
            "",
        ]
    )


def report_timer_text(interval_hours: int) -> str:
    if interval_hours not in REPORT_INTERVALS:
        raise ValueError(f"invalid report interval: {interval_hours!r}")
    return "\n".join(
        [
            "# Generated by Peel Settings",
            "# Do not edit by hand: your changes will be overwritten.",
            "[Unit]",
            "Description=Run a periodic Peel hardware health report",
            "",
            "[Timer]",
            "OnBootSec=15min",
            f"OnUnitActiveSec={int(interval_hours)}h",
            "Persistent=true",
            "",
            "[Install]",
            "WantedBy=timers.target",
            "",
        ]
    )


def write_report_units(
    home: Path | str | None, interval_hours: int
) -> tuple[Path, Path]:
    service_path, timer_path = report_unit_paths(home)
    _atomic_write_text(service_path, report_service_text())
    _atomic_write_text(timer_path, report_timer_text(interval_hours))
    return service_path, timer_path


def remove_report_units(home: Path | str | None) -> None:
    for path in report_unit_paths(home):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def format_systemd_time(value: str) -> str:
    text = " ".join(str(value or "").split())
    if not text or text in ("n/a", "0"):
        return ""
    match = re.match(
        r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+"
        r"(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}):\d{2}\s*(.*)$",
        text,
    )
    if match:
        suffix = f" {match.group(3)}" if match.group(3) else ""
        return f"{match.group(1)} {match.group(2)}{suffix}"
    match = re.match(
        r"^(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)min\s*)?"
        r"(?:(\d+(?:\.\d+)?)s)?$",
        text,
    )
    if match and any(match.groups()):
        days, hours, minutes, seconds = match.groups()
        parts = []
        if days:
            parts.append(f"{days}d")
        if hours:
            parts.append(f"{hours}h")
        if minutes:
            parts.append(f"{minutes}min")
        if not parts and seconds:
            parts.append(f"{int(float(seconds))}s")
        return "in " + " ".join(parts)
    return text


def _systemctl_show(
    systemctl: str, unit: str, *, user: bool = False
) -> dict[str, str]:
    command = [systemctl]
    if user:
        command.append("--user")
    command.extend(
        [
            "show",
            unit,
            "-p",
            "LoadState",
            "-p",
            "ActiveState",
            "-p",
            "UnitFileState",
            "-p",
            "NextElapseUSecRealtime",
            "-p",
            "NextElapseUSecMonotonic",
            "-p",
            "LastTriggerUSec",
        ]
    )
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(
            detail
            or f"systemctl show {unit} exited with status {completed.returncode}"
        )
    props: dict[str, str] = {}
    for line in completed.stdout.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        props[key.strip()] = value.strip()
    return props


def _run_command(command: list[str], timeout: float = 30.0) -> ReportActionResult:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return ReportActionResult(False, 127, str(exc))
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        return ReportActionResult(
            False,
            completed.returncode,
            detail or f"command exited with status {completed.returncode}",
        )
    return ReportActionResult(True, 0, "")


def collect_report_status(
    home: Path | str | None = None,
    systemctl_path: str | None = None,
) -> ReportStatus:
    prefs = read_report_prefs(report_config_path(home))
    enabled = bool(prefs["periodic_report"])
    interval = int(prefs["report_interval_hours"])
    notify_on_issues = bool(prefs["notify_on_issues"])
    systemctl = (
        shutil.which("systemctl")
        if systemctl_path is None
        else (systemctl_path or None)
    )
    if not systemctl:
        return ReportStatus(
            enabled,
            interval,
            notify_on_issues,
            False,
            False,
            "",
            "",
            "systemctl was not found on PATH",
        )
    try:
        props = _systemctl_show(systemctl, REPORT_TIMER, user=True)
    except Exception as exc:  # noqa: BLE001 - reported in the UI
        return ReportStatus(
            enabled,
            interval,
            notify_on_issues,
            False,
            False,
            "",
            "",
            str(exc),
        )
    if props.get("LoadState", "not-found") == "not-found":
        return ReportStatus(
            enabled, interval, notify_on_issues, False, False, "", "", ""
        )
    return ReportStatus(
        enabled,
        interval,
        notify_on_issues,
        props.get("ActiveState") == "active",
        props.get("UnitFileState") == "enabled",
        format_systemd_time(
            props.get("NextElapseUSecRealtime", "")
            or props.get("NextElapseUSecMonotonic", "")
        ),
        format_systemd_time(props.get("LastTriggerUSec", "")),
        "",
    )


def configure_report(
    home: Path | str | None,
    *,
    enabled: bool,
    interval_hours: int,
    notify_on_issues: bool = True,
    systemctl_path: str | None = None,
    prefs_path: Path | str | None = None,
) -> ReportActionResult:
    if interval_hours not in REPORT_INTERVALS:
        return ReportActionResult(False, 2, "Invalid report interval")
    path = (
        Path(prefs_path)
        if prefs_path is not None
        else report_config_path(home)
    )
    systemctl = (
        shutil.which("systemctl")
        if systemctl_path is None
        else (systemctl_path or None)
    )
    service_path, timer_path = report_unit_paths(home)
    had_units = service_path.exists() or timer_path.exists()
    if not enabled:
        if timer_path.exists():
            if not systemctl:
                return ReportActionResult(
                    False, 127, "systemctl was not found on PATH"
                )
            result = _run_command(
                [systemctl, "--user", "disable", "--now", REPORT_TIMER],
                timeout=30.0,
            )
            if not result.ok:
                return result
        remove_report_units(home)
        if had_units and systemctl:
            _run_command([systemctl, "--user", "daemon-reload"], timeout=15.0)
        write_report_prefs(
            path,
            enabled=False,
            interval_hours=interval_hours,
            notify_on_issues=notify_on_issues,
        )
        return ReportActionResult(True, 0, "Periodic hardware reports disabled")

    if not systemctl:
        return ReportActionResult(False, 127, "systemctl was not found on PATH")
    write_report_units(home, interval_hours)
    steps = [
        [systemctl, "--user", "daemon-reload"],
        [systemctl, "--user", "enable", "--now", REPORT_TIMER],
        [systemctl, "--user", "restart", REPORT_TIMER],
    ]
    for command in steps:
        result = _run_command(command, timeout=30.0)
        if not result.ok:
            remove_report_units(home)
            _run_command([systemctl, "--user", "daemon-reload"], timeout=15.0)
            return result
    write_report_prefs(
        path,
        enabled=True,
        interval_hours=interval_hours,
        notify_on_issues=notify_on_issues,
    )
    return ReportActionResult(True, 0, "Periodic hardware reports enabled")


def report_interval_label(hours: int) -> str:
    return REPORT_INTERVAL_LABELS.get(
        int(hours), f"Every {int(hours)} hours"
    )


__all__ = [
    "DEFAULT_REPORT_INTERVAL",
    "DEFAULT_REPORT_PREFS",
    "MAX_REPORTS",
    "REPORT_INTERVALS",
    "REPORT_INTERVAL_LABELS",
    "REPORT_SERVICE",
    "REPORT_TIMER",
    "ReportActionResult",
    "ReportStatus",
    "SavedReport",
    "collect_report_status",
    "configure_report",
    "format_report",
    "format_systemd_time",
    "latest_report_paths",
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
    "write_report",
    "write_report_prefs",
    "write_report_units",
]
