"""Stdlib-only data sources for the experimental GTK bar.

Watchers run in background threads and call their callback directly; the app
is responsible for bouncing updates onto the GTK main loop with
``GLib.idle_add``. Keeping the parsers and probes here makes them testable
without a display and without importing GI.
"""

from __future__ import annotations

import glob
import json
import os
import re
import struct
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

KEYMODE_MAP = {
    "media": {"label": "MEDIA", "icon": "󰎈"},
    "apps": {"label": "APPS", "icon": "󰀻"},
    "passthrough": {"label": "PASS", "icon": "󰌌"},
}

LAYOUT_ICONS = {
    "T": "󰕰",
    "S": "󰨞",
    "G": "󰝘",
    "M": "󰍉",
    "K": "󰓩",
    "CT": "󰕯",
    "RT": "󰕮",
    "VS": "󰨟",
    "VT": "󰕲",
    "VG": "󰝙",
    "VK": "󰓪",
    "DW": "󰏇",
    "F": "󰓅",
    "VF": "󰓄",
}

LAYOUT_MAP = {
    "English (US)": "US",
    "English (US, intl., with dead keys)": "US",
    "Arabic": "AR",
    "Arabic (qwerty)": "AR",
    "French": "FR",
    "German": "DE",
    "Spanish": "ES",
    "Russian": "RU",
    "Japanese": "JP",
}

TIMER_STATUS_PATH = Path("/tmp/timer_status.log")
DEFAULT_WEATHER = {
    "icon": "󰖕",
    "temp": "--",
    "feels": "--",
    "desc": "Weather",
    "temp_class": "temp-unknown",
}


class MangoStream:
    """Follow one ``mmsg watch <topic>`` stream and reconnect on failures."""

    def __init__(self, topic: str, callback):
        self.topic = topic
        self.callback = callback
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name=f"peelbar-{self.topic}", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                proc = subprocess.Popen(
                    ["mmsg", "watch", self.topic],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                )
            except OSError:
                self._stop.wait(2.0)
                continue
            with self._lock:
                self._proc = proc
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    if self._stop.is_set():
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    try:
                        self.callback(payload)
                    except Exception as exc:  # noqa: BLE001 - keep stream alive
                        print(f"peel-bar: {self.topic} callback failed: {exc}")
            except Exception as exc:  # noqa: BLE001 - watcher retries forever
                if not self._stop.is_set():
                    print(f"peel-bar: {self.topic} stream stopped: {exc}")
            finally:
                with self._lock:
                    if self._proc is proc:
                        self._proc = None
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=1)
                    except Exception:
                        try:
                            proc.kill()
                        except OSError:
                            pass
            if not self._stop.is_set():
                self._stop.wait(1.0)


def build_tags_state(payload) -> dict:
    """Normalize an all-tags payload into per-monitor lists and layouts."""
    tags_by_monitor: dict[str, list[dict]] = {}
    active_layout: dict[str, str] = {}
    if not isinstance(payload, dict):
        return {"tags": tags_by_monitor, "active_layout": active_layout}
    for entry in payload.get("all_tags", []):
        if not isinstance(entry, dict):
            continue
        monitor = str(entry.get("monitor") or "")
        if not monitor:
            continue
        tags = [tag for tag in entry.get("tags", []) if isinstance(tag, dict)]
        tags_by_monitor[monitor] = tags
        symbol = "T"
        for tag in tags:
            if tag.get("is_active"):
                symbol = str(tag.get("layout") or "T")
                break
        active_layout[monitor] = symbol
    return {"tags": tags_by_monitor, "active_layout": active_layout}


def build_keymode_state(payload) -> dict:
    if not isinstance(payload, dict):
        return {"name": "default", "label": "", "icon": "", "visible": False}
    mode = str(payload.get("keymode") or "default").lower()
    if mode == "default":
        return {"name": "default", "label": "", "icon": "", "visible": False}
    meta = KEYMODE_MAP.get(mode, {"label": mode.upper(), "icon": "󰌌"})
    return {
        "name": mode,
        "label": meta["label"],
        "icon": meta["icon"],
        "visible": True,
    }


def short_layout(full: str) -> str:
    if full in LAYOUT_MAP:
        return LAYOUT_MAP[full]
    clean = full.split("(")[0].strip()
    return clean[:2].upper() if len(clean) >= 2 else clean.upper()


def build_keyboard_state(payload) -> dict:
    full = "English (US)"
    if isinstance(payload, dict):
        full = str(payload.get("layout") or full)
    return {"full": full, "short": short_layout(full)}


def layout_icon(symbol: str) -> str:
    return LAYOUT_ICONS.get(symbol, "󰕰")


# ---------------------------------------------------------------------------
# Caps Lock (raw Linux input LED events, same approach as the eww module)
# ---------------------------------------------------------------------------

_EVENT_FMT = "llHHi"
_EVENT_SIZE = struct.calcsize(_EVENT_FMT)
EV_LED = 0x11
LED_CAPSL = 0x01


def _caps_lock_device(path: str) -> bool:
    import ctypes
    import fcntl

    eviocgbit = lambda ev, n: (  # noqa: E731
        0x80000000 | 0x00000000 | (n << 16) | (ord("E") << 8) | (0x20 + ev)
    )
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        buf = ctypes.create_string_buffer(4)
        fcntl.ioctl(fd, eviocgbit(EV_LED, 4), buf)
        return bool(int.from_bytes(buf.raw, "little") & (1 << LED_CAPSL))
    except OSError:
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _caps_lock_state(fd: int) -> bool:
    import ctypes
    import fcntl

    eviocgled = 0x80004519
    buf = ctypes.create_string_buffer(4)
    try:
        fcntl.ioctl(fd, eviocgled, buf)
        return bool(int.from_bytes(buf.raw, "little") & (1 << LED_CAPSL))
    except OSError:
        return False


class CapsWatcher:
    """Report Caps Lock state changes without polling."""

    def __init__(self, callback):
        self.callback = callback
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name="peelbar-caps", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        paths = [
            path
            for path in sorted(glob.glob("/dev/input/event*"))
            if _caps_lock_device(path)
        ]
        fds: list[int] = []
        for path in paths:
            try:
                fds.append(os.open(path, os.O_RDONLY | os.O_NONBLOCK))
            except OSError:
                pass
        if not fds:
            try:
                self.callback(False)
            except Exception:
                pass
            return
        last = _caps_lock_state(fds[0])
        try:
            self.callback(last)
        except Exception:
            pass
        buf = bytearray(_EVENT_SIZE)
        try:
            while not self._stop.is_set():
                import select

                try:
                    readable, _, _ = select.select(fds, [], [], 0.5)
                except (OSError, ValueError):
                    break
                for fd in readable:
                    while True:
                        try:
                            data = os.read(fd, _EVENT_SIZE)
                        except BlockingIOError:
                            break
                        except OSError:
                            break
                        if len(data) < _EVENT_SIZE:
                            continue
                        _sec, _usec, etype, code, value = struct.unpack(
                            _EVENT_FMT, data
                        )
                        if etype == EV_LED and code == LED_CAPSL:
                            state = bool(value)
                            if state != last:
                                last = state
                                try:
                                    self.callback(state)
                                except Exception:
                                    pass
        finally:
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass


# ---------------------------------------------------------------------------
# Network / CPU / memory
# ---------------------------------------------------------------------------

def _default_iface() -> str | None:
    try:
        with open("/proc/net/route", encoding="utf-8") as handle:
            for line in handle:
                fields = line.split()
                if (
                    len(fields) >= 4
                    and fields[1] == "00000000"
                    and (int(fields[3], 16) & 2)
                ):
                    return fields[0]
    except (OSError, ValueError):
        pass
    return None


def _read_iface_bytes(iface: str | None) -> tuple[int, int]:
    if not iface:
        return 0, 0
    try:
        with open("/proc/net/dev", encoding="utf-8") as handle:
            for line in handle:
                if line.strip().startswith(f"{iface}:"):
                    stats = line.split(":", 1)[1].split()
                    return int(stats[0]), int(stats[8])
    except (OSError, ValueError, IndexError):
        pass
    return 0, 0


def format_speed(value: float) -> str:
    if value < 1024:
        return f"{int(value)} B/s"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB/s"
    return f"{value / (1024 * 1024):.1f} MB/s"


class NetworkMonitor:
    def __init__(self):
        self.iface = _default_iface()
        self.rx, self.tx = _read_iface_bytes(self.iface)
        self.sampled_at = time.monotonic()

    def sample(self) -> dict:
        now = time.monotonic()
        dt = max(0.001, now - self.sampled_at)
        self.sampled_at = now
        iface = _default_iface()
        rx, tx = _read_iface_bytes(iface)
        if iface != self.iface or self.rx == 0 and self.tx == 0:
            down = up = 0.0
        else:
            down = (rx - self.rx) / dt if rx >= self.rx else float(rx) / dt
            up = (tx - self.tx) / dt if tx >= self.tx else float(tx) / dt
        self.iface = iface
        self.rx, self.tx = rx, tx
        if iface and iface.startswith("w"):
            icon = "󰤨"
        elif iface:
            icon = "󰈀"
        else:
            icon = "󰤭"
        return {
            "iface": iface or "",
            "label": iface or "Disconnected",
            "icon": icon,
            "down": format_speed(down),
            "up": format_speed(up),
        }


def _cpu_times() -> tuple[int, int] | None:
    try:
        with open("/proc/stat", encoding="utf-8") as handle:
            line = handle.readline()
    except OSError:
        return None
    if not line.startswith("cpu "):
        return None
    try:
        values = [int(part) for part in line.split()[1:]]
    except ValueError:
        return None
    if len(values) < 4:
        return None
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return sum(values), idle


class CpuMonitor:
    def __init__(self):
        self.previous = _cpu_times()

    def sample(self) -> float | None:
        current = _cpu_times()
        if current is None:
            return None
        previous = self.previous
        self.previous = current
        if previous is None:
            return None
        total_diff = current[0] - previous[0]
        idle_diff = current[1] - previous[1]
        if total_diff <= 0:
            return None
        busy = max(0.0, min(1.0, (total_diff - idle_diff) / total_diff))
        return busy * 100.0


def read_ram_percent() -> float | None:
    try:
        with open("/proc/meminfo", encoding="utf-8") as handle:
            data = {}
            for line in handle:
                key, _, rest = line.partition(":")
                data[key] = int(rest.split()[0])
    except (OSError, ValueError, IndexError):
        return None
    total = data.get("MemTotal")
    available = data.get("MemAvailable")
    if not total or available is None:
        return None
    used = max(0, total - available)
    return used / total * 100.0


# ---------------------------------------------------------------------------
# Weather (wttr.in) and timer state
# ---------------------------------------------------------------------------

def _weather_icon(condition: str) -> str:
    if any(word in condition for word in ("cloud", "overcast")):
        return ""
    if any(word in condition for word in ("clear", "sunny", "sun")):
        return "󰖙"
    if any(word in condition for word in ("rain", "drizzle", "shower")):
        return "󰖗"
    if "snow" in condition:
        return "󰖘"
    if any(word in condition for word in ("thunder", "storm")):
        return ""
    if any(word in condition for word in ("fog", "mist", "haze")):
        return "󰖑"
    return "󰖕"


def fetch_weather(location: str = "Cairo", timeout: float = 5.0) -> dict:
    url = f"https://wttr.in/{location}?format=%C+%t+%f"
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "curl/7.68.0"}
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read().decode("utf-8").strip()
        if not data:
            raise ValueError("empty response")
        condition, temp, feels = data.split("+")
        condition_clean = condition.strip().lower()
        temp_clean = temp.strip()
        match = re.search(r"[-+]?\d+", temp_clean)
        if match:
            value = int(match.group())
            temp_class = (
                "temp-cold" if value < 10 else ("temp-hot" if value >= 25 else "temp-warm")
            )
        else:
            temp_class = "temp-unknown"
        return {
            "icon": _weather_icon(condition_clean),
            "temp": temp_clean,
            "feels": feels.strip(),
            "desc": condition.strip(),
            "temp_class": temp_class,
        }
    except Exception:
        return {
            "icon": "󰅚",
            "temp": "?",
            "feels": "?",
            "desc": "Error",
            "temp_class": "temp-unknown",
        }


def parse_timer_state(data) -> dict | None:
    if not isinstance(data, dict):
        return None
    return {
        "text": str(data.get("text") or "󰔟 25:00"),
        "class": str(data.get("class") or ""),
        "stage": str(data.get("stage") or ""),
    }


def read_timer_state(path: Path | str = TIMER_STATUS_PATH) -> dict | None:
    try:
        lines = [
            line.strip()
            for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except OSError:
        return None
    if not lines:
        return None
    try:
        data = json.loads(lines[-1])
    except json.JSONDecodeError:
        return None
    return parse_timer_state(data)


class TimerStream:
    """Follow ``/tmp/timer_status.log`` like ``tail -F`` instead of polling."""

    def __init__(self, callback, path: Path | str = TIMER_STATUS_PATH):
        self.callback = callback
        self.path = str(path)
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.active = False

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name="peelbar-timer-stream", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                proc = subprocess.Popen(
                    ["tail", "-F", "-n", "1", self.path],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                )
            except OSError:
                return
            with self._lock:
                self._proc = proc
            self.active = True
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    if self._stop.is_set():
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    state = parse_timer_state(payload)
                    if state is None:
                        continue
                    try:
                        self.callback(state)
                    except Exception as exc:  # noqa: BLE001 - keep stream alive
                        print(f"peel-bar: timer callback failed: {exc}")
            except Exception:
                pass
            finally:
                self.active = False
                with self._lock:
                    if self._proc is proc:
                        self._proc = None
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=1)
                    except Exception:
                        try:
                            proc.kill()
                        except OSError:
                            pass
            if not self._stop.is_set():
                self._stop.wait(1.0)
