import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from peel.config import load_config
from peelgen.schema.defaults import (
    RECORD_CONTAINERS,
    RECORD_WEBM_AUDIO_CODEC,
    record_codec_for_container,
)

DEFAULT_SAVE_DIR = ""
DEFAULT_CONTAINER = "mkv"
DEFAULT_CODEC = "libx264"
DEFAULT_PRESET = "fast"
DEFAULT_CRF = 22
DEFAULT_FPS = 0
DEFAULT_PIXEL_FORMAT = "auto"
VP9_CPU_USED = {
    "ultrafast": 8,
    "superfast": 7,
    "veryfast": 5,
    "faster": 4,
    "fast": 3,
    "medium": 2,
    "slow": 1,
    "slower": 0,
    "veryslow": 0,
    "placebo": 0,
}


def _record_config() -> dict:
    return load_config()["record"]


def get_default_monitor_audio() -> str | None:
    if not shutil.which("pactl"):
        return None
    try:
        sink = subprocess.check_output(
            ["pactl", "get-default-sink"], text=True, stderr=subprocess.DEVNULL
        ).strip()
        return f"{sink}.monitor" if sink else None
    except subprocess.CalledProcessError:
        return None


def _parse_monitor_names(output: str) -> list[str]:
    monitors: list[str] = []
    for line in output.splitlines():
        if "Name:" not in line:
            continue
        parts = line.split("Name:", 1)[1].split()
        if parts and parts[0] not in monitors:
            monitors.append(parts[0])
    return monitors


def list_monitor_names() -> list[str]:
    """Return connected output names reported by `wf-recorder -L`."""
    try:
        result = subprocess.run(
            ["wf-recorder", "-L"],
            capture_output=True,
            text=True,
            check=True,
            timeout=3,
        )
    except Exception:
        return []
    return _parse_monitor_names(result.stdout)


def focused_monitor() -> str | None:
    """Return the currently focused output name, if a compositor reports it."""
    probes = []
    if shutil.which("niri"):
        probes.append(("niri", ["niri", "msg", "--json", "focused-output"]))
    if shutil.which("hyprctl"):
        probes.append(("hyprctl", ["hyprctl", "-j", "monitors"]))
    if shutil.which("swaymsg"):
        probes.append(("swaymsg", ["swaymsg", "-t", "get_outputs"]))
    for kind, argv in probes:
        try:
            raw = subprocess.check_output(
                argv, text=True, stderr=subprocess.DEVNULL, timeout=1.5
            )
            data = json.loads(raw)
        except Exception:
            continue
        if kind == "niri" and isinstance(data, dict):
            name = data.get("name")
            if isinstance(name, str) and name:
                return name
        elif kind == "hyprctl" and isinstance(data, list):
            for monitor in data:
                if isinstance(monitor, dict) and monitor.get("focused"):
                    name = monitor.get("name")
                    if isinstance(name, str) and name:
                        return name
        elif kind == "swaymsg" and isinstance(data, list):
            for output in data:
                if isinstance(output, dict) and output.get("focused"):
                    name = output.get("name")
                    if isinstance(name, str) and name:
                        return name
    return None


def list_monitors() -> str | None:
    """List monitors with `wf-recorder -L` and prompt for one to record."""
    try:
        result = subprocess.run(
            ["wf-recorder", "-L"], capture_output=True, text=True, check=True
        )
    except FileNotFoundError:
        print("[-] wf-recorder is not installed or not found in PATH.")
        return None
    except subprocess.CalledProcessError as e:
        print(f"[-] Error while listing monitors: {e}")
        return None
    monitors = _parse_monitor_names(result.stdout)
    print("\n[+] Connected Monitors:")
    for idx, monitor in enumerate(monitors, start=1):
        print(f"{idx}. {monitor}")
    if not monitors:
        print("[-] No monitors detected.")
        return None
    if len(monitors) == 1:
        return monitors[0]
    if not sys.stdin.isatty():
        print(
            "[-] Multiple monitors found. Pass one with --monitor <name> "
            "when not running interactively (see `wf-recorder -L`)."
        )
        return None
    while True:
        try:
            choice = input(f"Select monitor [1-{len(monitors)}]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n[-] Monitor selection cancelled.")
            return None
        if choice.isdigit() and 1 <= int(choice) <= len(monitors):
            return monitors[int(choice) - 1]
        print("[-] Invalid selection. Please try again.")


def snap_geometry_even(geom: str) -> str:
    try:
        pos, size = geom.strip().split(" ")
        w, h = map(int, size.split("x"))
        w -= w % 2
        h -= h % 2
        if w >= 2 and h >= 2:
            return f"{pos} {w}x{h}"
    except ValueError:
        pass
    return geom.strip()


def _container_for_output(filename: str, cfg: dict) -> str:
    suffix = Path(filename).suffix.lstrip(".").lower()
    if suffix in RECORD_CONTAINERS:
        return suffix
    configured = str(cfg.get("container") or DEFAULT_CONTAINER).strip().lower()
    return configured if configured in RECORD_CONTAINERS else DEFAULT_CONTAINER


def build_wf_command(
    filename: str,
    geometry: str | None = None,
    output_name: str | None = None,
    cfg: dict | None = None,
) -> list[str]:
    if cfg is None:
        cfg = _record_config()
    container = _container_for_output(filename, cfg)
    codec = record_codec_for_container(
        container, str(cfg.get("codec") or DEFAULT_CODEC)
    )
    preset = str(cfg.get("preset") or DEFAULT_PRESET)
    crf = cfg.get("crf", DEFAULT_CRF)
    pixel_format = str(cfg.get("pixel_format") or DEFAULT_PIXEL_FORMAT)
    try:
        fps = int(cfg.get("fps") or DEFAULT_FPS)
    except (TypeError, ValueError):
        fps = DEFAULT_FPS
    cmd = ["wf-recorder", "-c", codec]
    if codec in ("libx264", "libx264rgb", "libx265"):
        cmd.extend(["-p", f"preset={preset}", "-p", f"crf={crf}"])
    elif codec == "libvpx-vp9":
        cpu_used = VP9_CPU_USED.get(preset, 2)
        cmd.extend(
            [
                "-p",
                f"crf={crf}",
                "-p",
                f"cpu-used={cpu_used}",
                "-p",
                "b:v=0",
            ]
        )
    elif codec.endswith("_vaapi"):
        cmd.extend(["-p", f"qp={crf}"])
    else:
        cmd.extend(["-p", f"crf={crf}", "-p", f"preset={preset}"])
    if pixel_format != "auto" and codec in ("libx264", "libx265", "libvpx-vp9"):
        cmd.extend(["-x", pixel_format])
    if fps > 0:
        cmd.extend(["-r", str(fps)])
    cmd.extend(["-f", filename])

    if cfg.get("audio", True):
        if container == "webm":
            cmd.extend(["-C", RECORD_WEBM_AUDIO_CODEC])
        audio_source = str(cfg.get("audio_source") or "").strip()
        if audio_source and audio_source != "auto":
            cmd.append(f"--audio={audio_source}")
        else:
            audio_monitor = get_default_monitor_audio()
            if audio_monitor:
                cmd.append(f"--audio={audio_monitor}")
            else:
                cmd.append("-a")

    if output_name:
        cmd.extend(["-o", output_name])
    elif geometry:
        cmd.extend(["-g", geometry])

    return cmd


def _default_filename(cfg: dict) -> str:
    container = str(cfg.get("container") or DEFAULT_CONTAINER).lstrip(".") or DEFAULT_CONTAINER
    return f"recording_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{container}"


def _resolve_output(filename: str, cfg: dict) -> str:
    path = Path(filename).expanduser()
    save_dir = str(cfg.get("save_dir") or "").strip()
    if not path.is_absolute() and save_dir:
        path = Path(save_dir).expanduser() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def start_recording(quick: bool = False, monitor: str | None = None):
    cfg = _record_config()
    default_filename = _default_filename(cfg)

    # -m: Whole monitor mode (explicit name or picker prompt)
    if monitor is not None:
        target_output = monitor if monitor != "__AUTO__" else list_monitors()
        if not target_output:
            print("[-] No monitor selected. Pass one with -m <name> (see `wf-recorder -L`).")
            sys.exit(1)

        filename = default_filename if quick else (
            input(f"\nEnter output filename [default: {default_filename}]: ").strip() or default_filename
        )
        filename = _resolve_output(filename, cfg)
        cmd = build_wf_command(filename, output_name=target_output, cfg=cfg)

    # -q: Quick area selection immediately with slurp, no filename prompt
    elif quick:
        try:
            geom_res = subprocess.run(["slurp"], capture_output=True, text=True, check=True)
            geometry = snap_geometry_even(geom_res.stdout)
        except Exception as e:
            print(f"[-] Slurp cancelled or failed: {e}")
            sys.exit(1)

        filename = _resolve_output(default_filename, cfg)
        cmd = build_wf_command(filename, geometry=geometry, cfg=cfg)

    # Default interactive mode
    else:
        print("=== wf-recorder Interactive Helper ===")
        print("\n[+] Select Recording Region:")
        print("1. Full Screen (Default)")
        print("2. Interactive Selection (using slurp)")
        region_choice = input("Select region type [1/2, default 1]: ").strip()

        geometry = None
        if region_choice == "2":
            try:
                print("-> Click and drag to select area with slurp...")
                geom_res = subprocess.run(["slurp"], capture_output=True, text=True, check=True)
                geometry = snap_geometry_even(geom_res.stdout)
            except Exception as e:
                print(f"[-] Slurp cancelled or failed: {e}. Falling back to full screen.")

        filename = input(f"\nEnter output filename [default: {default_filename}]: ").strip()
        if not filename:
            filename = default_filename
        filename = _resolve_output(filename, cfg)

        cmd = build_wf_command(filename, geometry=geometry, cfg=cfg)

    print(f"\n[+] Output file: {filename}")
    print(f"\n[+] Starting recording...")
    print(f"[+] Command: {' '.join(cmd)}")
    print("[+] Press Ctrl+C in this terminal to stop recording and save the file.\n")

    try:
        subprocess.run(cmd)
    except KeyboardInterrupt:
        print("\n[+] Recording stopped and saved successfully!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="wf-recorder Helper")
    parser.add_argument(
        "-q", "--quick",
        action="store_true",
        help="Quick mode: open slurp immediately, max quality, auto filename",
    )
    parser.add_argument(
        "-m", "--monitor",
        nargs="?",
        const="__AUTO__",
        default=None,
        help="Record whole monitor (optionally specify output name, e.g. HDMI-A-1 or eDP-1)",
    )
    args = parser.parse_args()
    start_recording(quick=args.quick, monitor=args.monitor)
