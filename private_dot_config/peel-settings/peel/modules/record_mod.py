import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from peel.config import load_config

DEFAULT_SAVE_DIR = ""
DEFAULT_CONTAINER = "mkv"
DEFAULT_CODEC = "libx264rgb"
DEFAULT_PRESET = "fast"
DEFAULT_CRF = 18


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


def list_monitors() -> str | None:
    """Returns a list of the currently connected monitors using `wf-recorder -L`. and let the user select one if multiple are found."""
    try:
        result = subprocess.run(["wf-recorder", "-L"], capture_output=True, text=True, check=True)
        # wf-recorder output is 1. Name: eDP-1 Description: Thermotrex Corporation 0x1560 (eDP-1) we can extract the monitor names from this output
        monitors = []
        for line in result.stdout.splitlines():
            if line.find("Name:"):
                name = line.split("Name:")[1].split()[0]
                monitors.append(name)
        print("\n[+] Connected Monitors:")
        for idx, monitor in enumerate(monitors, start=1):
            print(f"{idx}. {monitor}")
        if not monitors:
            print("[-] No monitors detected.")
            return None
        selected_monitor = None
        if len(monitors) == 1:
            selected_monitor = monitors[0]
        else:
            while True:
                choice = input(f"Select monitor [1-{len(monitors)}]: ").strip()
                if choice.isdigit() and 1 <= int(choice) <= len(monitors):
                    selected_monitor = monitors[int(choice) - 1]
                    break
                else:
                    print("[-] Invalid selection. Please try again.")
        return selected_monitor
    except FileNotFoundError:
        print("[-] wf-recorder is not installed or not found in PATH.")
        return None
    except subprocess.CalledProcessError as e:
        print(f"[-] Error while listing monitors: {e}")
        return None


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


def build_wf_command(
    filename: str,
    geometry: str | None = None,
    output_name: str | None = None,
    cfg: dict | None = None,
) -> list[str]:
    if cfg is None:
        cfg = _record_config()
    cmd = [
        "wf-recorder",
        "-c", str(cfg.get("codec") or DEFAULT_CODEC),
        "-p", f"crf={cfg.get('crf', DEFAULT_CRF)}",
        "-p", f"preset={cfg.get('preset') or DEFAULT_PRESET}",
        "-f", filename,
    ]

    if cfg.get("audio", True):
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

    # -m: Whole monitor mode (explicit name or auto-detected current monitor)
    if monitor is not None:
        target_output = monitor if monitor != "__AUTO__" else list_monitors()
        if not target_output:
            print("[-] Could not auto-detect active monitor. Pass its name with -m <name> (see `wf-recorder -L`).")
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
