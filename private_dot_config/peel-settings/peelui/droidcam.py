"""Runtime helpers for DroidCam connections and camera preview/recording.

This module is deliberately free of GTK imports so its config parsing,
loopback detection and command-building helpers can be unit-tested with the
plain Python environment.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
from datetime import datetime
from pathlib import Path

MODE_WIFI = "wifi"
MODE_ADB = "adb"
MODE_VALUES = (MODE_WIFI, MODE_ADB)
MODE_LABELS = {
    MODE_WIFI: "Wi-Fi / LAN (phone IP)",
    MODE_ADB: "USB (ADB)",
}
DEFAULT_PORT = 4747
DEFAULT_SIZE = ""
DEFAULT_RECORD_DIR = "~/Videos/Peel"
DEFAULT_CONFIG_PATH = Path.home() / ".config" / "droidcam"
ROTATION_VALUES = (0, 90, 180, 270)
ROTATION_LABELS = {
    0: "0° (no rotation)",
    90: "90° clockwise",
    180: "180°",
    270: "270° clockwise (90° counter-clockwise)",
}
SYS_VIDEO_ROOT = Path("/sys/class/video4linux")


# ---------------------------------------------------------------------------
# DroidCam GUI configuration (read-only)
# ---------------------------------------------------------------------------


def is_valid_size(value: str) -> bool:
    return bool(
        re.match(r"^[1-9][0-9]{1,4}x[1-9][0-9]{1,4}$", value or "")
    )


def parse_droidcam_config(text: str) -> dict:
    """Parse the key=value file written by the DroidCam desktop app."""
    result = {"ip": "", "port": DEFAULT_PORT, "size": DEFAULT_SIZE}
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "ip":
            result["ip"] = value
        elif key == "port":
            try:
                port = int(value)
            except ValueError:
                continue
            if 1 <= port <= 65535:
                result["port"] = port
        elif key == "size":
            if is_valid_size(value):
                result["size"] = value
    return result


def read_droidcam_config(path: Path | str | None = None) -> dict:
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    try:
        text = config_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"ip": "", "port": DEFAULT_PORT, "size": DEFAULT_SIZE}
    return parse_droidcam_config(text)


def resolve_connection(
    mode: str, ip: str, port: int, size: str, config: dict | None = None
) -> dict:
    """Fill blank Wi-Fi IP/size fields from the DroidCam config defaults."""
    config = config or {}
    ip = (ip or "").strip()
    size = (size or "").strip()
    if mode == MODE_WIFI and not ip:
        ip = str(config.get("ip") or "").strip()
    if not size:
        config_size = str(config.get("size") or "").strip()
        if is_valid_size(config_size):
            size = config_size
    raw_port = port
    if raw_port in (None, ""):
        raw_port = config.get("port", DEFAULT_PORT)
    try:
        port_value = int(raw_port)
    except (TypeError, ValueError):
        try:
            port_value = int(config.get("port", DEFAULT_PORT))
        except (TypeError, ValueError):
            port_value = DEFAULT_PORT
    if not 1 <= port_value <= 65535:
        port_value = DEFAULT_PORT
    return {"mode": mode, "ip": ip, "port": port_value, "size": size}


# ---------------------------------------------------------------------------
# V4L2 device detection and stream state
# ---------------------------------------------------------------------------


def list_camera_devices(
    sys_video_root: Path | str = SYS_VIDEO_ROOT,
    dev_root: Path | str = "/dev",
) -> list[dict]:
    """List V4L2 capture nodes with their sysfs labels and drivers."""
    sys_root = Path(sys_video_root)
    devices_root = Path(dev_root)
    try:
        entries = sorted(sys_root.iterdir(), key=lambda item: item.name)
    except OSError:
        return []
    cameras: list[dict] = []
    for entry in entries:
        name = entry.name
        if not name.startswith("video"):
            continue
        device_path = devices_root / name
        if not device_path.exists():
            continue
        try:
            index = (entry / "index").read_text().strip()
        except OSError:
            index = "0"
        if index not in ("", "0"):
            # Metadata or secondary node; the capture node has index 0.
            continue
        try:
            label = (
                (entry / "name")
                .read_text(encoding="utf-8", errors="replace")
                .strip()
            )
        except OSError:
            label = ""
        if not label:
            label = name
        driver = ""
        try:
            driver_link = entry / "device" / "driver"
            if driver_link.exists() or driver_link.is_symlink():
                driver = Path(os.path.realpath(driver_link)).name
        except OSError:
            pass
        lower = label.lower()
        virtual = (
            driver.startswith("v4l2loopback")
            or "dummy video device" in lower
            or "droidcam" in lower
            or "loopback" in lower
            or (entry / "buffers").exists()
        )
        cameras.append(
            {
                "path": str(device_path),
                "name": label,
                "driver": driver,
                "virtual": virtual,
                "label": f"{label} ({device_path})",
            }
        )

    def sort_key(camera: dict):
        digits = re.sub(r"\D", "", camera["path"].rsplit("/", 1)[-1])
        return (
            bool(camera.get("virtual")),
            int(digits) if digits else 0,
            camera["path"],
        )

    cameras.sort(key=sort_key)
    return cameras


def is_loopback_camera(camera: dict) -> bool:
    return bool(camera.get("virtual"))


def loopback_cameras(devices: list[dict]) -> list[dict]:
    """Return v4l2loopback / DroidCam virtual devices sorted by number."""
    selected = [device for device in devices if is_loopback_camera(device)]

    def sort_key(camera: dict):
        name = str(camera.get("name") or "").lower()
        digits = re.sub(r"\D", "", str(camera.get("path") or ""))
        return (
            "droidcam" not in name,
            int(digits) if digits else 0,
            str(camera.get("path") or ""),
        )

    selected.sort(key=sort_key)
    return selected


def camera_device_choices(
    devices: list[dict], current: str = ""
) -> list[tuple[str, str]]:
    """Build device dropdown (value, label) pairs, keeping missing choices."""
    choices: list[tuple[str, str]] = [
        ("", "Auto (DroidCam loopback device)")
    ]
    seen: set[str] = set()
    for camera in loopback_cameras(devices):
        path = str(camera.get("path") or "")
        if not path or path in seen:
            continue
        seen.add(path)
        name = str(camera.get("name") or path)
        choices.append((path, f"{name} ({path})"))
    values = {value for value, _label in choices}
    current = (current or "").strip()
    if current and current not in values:
        choices.insert(1, (current, f"{current} (not connected)"))
    return choices


def resolve_device(source: str, devices: list[dict]) -> dict | None:
    """Resolve an auto/explicit loopback device choice to a camera dict."""
    loopbacks = loopback_cameras(devices)
    source = (source or "").strip()
    if not source:
        return loopbacks[0] if loopbacks else None
    for camera in loopbacks:
        if camera.get("path") == source:
            return camera
    return None


def device_sysfs_buffers_path(
    device: str, sys_root: Path | str = SYS_VIDEO_ROOT
) -> Path | None:
    name = os.path.basename(str(device or ""))
    if not re.match(r"^video[0-9]+$", name):
        return None
    return Path(sys_root) / name / "buffers"


def read_stream_buffers(
    device: str, sys_root: Path | str = SYS_VIDEO_ROOT
) -> int | None:
    path = device_sysfs_buffers_path(device, sys_root)
    if path is None:
        return None
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
        return int(raw)
    except (OSError, ValueError):
        return None


def is_stream_active(
    device: str, sys_root: Path | str = SYS_VIDEO_ROOT
) -> bool:
    """True when the v4l2loopback device has active producer buffers."""
    buffers = read_stream_buffers(device, sys_root)
    return buffers is not None and buffers > 0


# ---------------------------------------------------------------------------
# DroidCam client command / log helpers
# ---------------------------------------------------------------------------


def build_droidcam_command(
    mode: str,
    ip: str,
    port: int,
    size: str = "",
    device: str = "",
    executable: str = "droidcam-cli",
) -> list[str]:
    """Build a headless, video-only droidcam-cli connection command."""
    if mode not in MODE_VALUES:
        raise ValueError(f"Unsupported DroidCam mode: {mode}")
    try:
        port_value = int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid DroidCam port") from exc
    if not 1 <= port_value <= 65535:
        raise ValueError("DroidCam port must be between 1 and 65535")
    command = [executable, "-nocontrols", "-v"]
    size = (size or "").strip()
    if size:
        if not is_valid_size(size):
            raise ValueError("Video size must look like 640x480")
        command.append(f"-size={size}")
    device = (device or "").strip()
    if device:
        command.append(f"-dev={device}")
    if mode == MODE_WIFI:
        ip = (ip or "").strip()
        if not ip:
            raise ValueError("Wi-Fi mode needs the phone IP address")
        command.extend([ip, str(port_value)])
    else:
        command.extend(["adb", str(port_value)])
    return command


def find_droidcam_cli() -> str | None:
    return shutil.which("droidcam-cli")


def client_failure_hint(text: str) -> str:
    """Return the latest recognizable error line from droidcam-cli output."""
    tokens = (
        "connection refused",
        "connect failed",
        "no devices detected",
        "error:",
        "failed",
        "offline",
        "unauthorized",
        "not found",
        "busy with another client",
        "unable to",
    )
    for line in reversed((text or "").splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        lowered = stripped.lower()
        if any(token in lowered for token in tokens):
            return stripped
    return ""


def read_client_log_tail(
    log_path: Path | str | None, limit: int = 3
) -> tuple[list[str], str]:
    """Return (last lines, failure hint) from the managed client log."""
    if log_path is None:
        return [], ""
    try:
        text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-limit:], client_failure_hint(text)


# ---------------------------------------------------------------------------
# Recording paths / commands
# ---------------------------------------------------------------------------


def format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def camera_record_path(
    record_dir: str | Path | None,
    now: datetime | None = None,
    suffix: str = ".mp4",
) -> Path:
    raw = str(record_dir).strip() if record_dir is not None else ""
    if not raw:
        raw = DEFAULT_RECORD_DIR
    directory = Path(raw).expanduser()
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    candidate = directory / f"droidcam-{stamp}{suffix}"
    counter = 1
    while candidate.exists():
        candidate = directory / f"droidcam-{stamp}-{counter}{suffix}"
        counter += 1
    return candidate


def normalize_rotation(value) -> int:
    try:
        rotation = int(value)
    except (TypeError, ValueError):
        return 0
    return rotation if rotation in ROTATION_VALUES else 0


def rotation_filter(value) -> str:
    """Return the ffmpeg/ffplay video filter for a clockwise rotation."""
    rotation = normalize_rotation(value)
    if rotation == 90:
        return "transpose=1"
    if rotation == 180:
        return "hflip,vflip"
    if rotation == 270:
        return "transpose=2"
    return ""


def find_preview_player() -> tuple[str, str] | None:
    mpv = shutil.which("mpv")
    if mpv:
        return ("mpv", mpv)
    ffplay = shutil.which("ffplay")
    if ffplay:
        return ("ffplay", ffplay)
    return None


def host_preview_command(
    path: str,
    player_kind: str = "mpv",
    player_path: str | None = None,
    rotation=0,
) -> list[str]:
    executable = player_path or ("mpv" if player_kind == "mpv" else "ffplay")
    rotation = normalize_rotation(rotation)
    if player_kind == "ffplay":
        command = [
            executable,
            "-hide_banner",
            "-loglevel",
            "error",
        ]
        video_filter = rotation_filter(rotation)
        if video_filter:
            command.extend(["-vf", video_filter])
        command.extend(
            [
                "-f",
                "v4l2",
                "-i",
                str(path),
                "-window_title",
                "Peel Camera",
            ]
        )
        return command
    command = [
        executable,
        "--no-config",
        "--force-window=yes",
        "--title=Peel Camera",
        "--autofit=960x720",
    ]
    if rotation:
        command.append(f"--video-rotate={rotation}")
    command.append(f"av://v4l2:{path}")
    return command


def preview_stdin_command(
    player_kind: str = "mpv",
    player_path: str | None = None,
) -> list[str]:
    executable = player_path or ("mpv" if player_kind == "mpv" else "ffplay")
    if player_kind == "ffplay":
        return [
            executable,
            "-hide_banner",
            "-loglevel",
            "error",
            "-window_title",
            "Peel Camera",
            "-i",
            "pipe:0",
        ]
    return [
        executable,
        "--no-config",
        "--force-window=yes",
        "--title=Peel Camera",
        "--autofit=960x720",
        "-",
    ]


def _host_input_args(path: str) -> list[str]:
    return ["-f", "v4l2", "-i", str(path)]


def _host_encode_args(rotation=0) -> list[str]:
    args: list[str] = []
    video_filter = rotation_filter(rotation)
    if video_filter:
        args.extend(["-vf", video_filter])
    args.extend(
        [
            "-map",
            "0:v:0",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
        ]
    )
    return args


def host_record_command(
    path: str,
    output: str | Path,
    ffmpeg_path: str = "ffmpeg",
    rotation=0,
) -> list[str]:
    return [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-n",
        *_host_input_args(path),
        *_host_encode_args(rotation),
        "-movflags",
        "+faststart",
        str(output),
    ]


def _escape_tee_url(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )


def host_combined_command(
    path: str,
    output: str | Path,
    ffmpeg_path: str = "ffmpeg",
    rotation=0,
) -> list[str]:
    escaped = _escape_tee_url(str(output))
    tee = f"[f=mpegts]pipe:1|[f=mp4:movflags=+faststart]{escaped}"
    return [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-n",
        *_host_input_args(path),
        *_host_encode_args(rotation),
        "-f",
        "tee",
        tee,
    ]


def terminate_process_group(proc: subprocess.Popen, sig: int) -> None:
    """Signal a process started with start_new_session=True."""
    try:
        os.killpg(proc.pid, sig)
    except OSError:
        try:
            proc.send_signal(sig)
        except OSError:
            pass
