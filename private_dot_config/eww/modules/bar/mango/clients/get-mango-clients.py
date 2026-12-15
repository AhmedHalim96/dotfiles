import json
import subprocess
import os
import glob
import select
import signal
import threading
import time
from functools import lru_cache

DEBOUNCE = 0.05  # seconds of quiet before emitting

# Stable bar order.  Mango reorders its client list when a minimized window is
# restored, so keep our own first-seen order per client id.  Persist it for the
# current compositor session so `eww reload` does not reshuffle the bar either.
SLOT_CACHE = os.path.expanduser("~/.cache/eww/client-slots.json")
INSTANCE_SIGNATURE = os.environ.get("MANGO_INSTANCE_SIGNATURE", "")


def load_slots():
    if not INSTANCE_SIGNATURE:
        return {}, [0]
    try:
        with open(SLOT_CACHE) as f:
            data = json.load(f)
        if data.get("signature") != INSTANCE_SIGNATURE:
            return {}, [0]
        slots = {int(k): int(v) for k, v in data.get("slots", {}).items()}
        counter = int(data.get("counter", max(slots.values(), default=-1) + 1))
        return slots, [counter]
    except Exception:
        return {}, [0]


def save_slots(slots, counter):
    if not INSTANCE_SIGNATURE:
        return
    try:
        os.makedirs(os.path.dirname(SLOT_CACHE), exist_ok=True)
        tmp = SLOT_CACHE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(
                {
                    "signature": INSTANCE_SIGNATURE,
                    "counter": counter[0],
                    "slots": {str(k): v for k, v in slots.items()},
                },
                f,
            )
        os.replace(tmp, SLOT_CACHE)
    except Exception:
        pass


# Icon resolution
# ---------------------------------------------------------------------------

DESKTOP_DIRS = [
    os.path.expanduser("~/.local/share/applications"),
    "/usr/local/share/applications",
    "/usr/share/applications",
    "/var/lib/flatpak/exports/share/applications",
    os.path.expanduser("~/.local/share/flatpak/exports/share/applications"),
    "/run/host/usr/share/applications",
]

ICON_DIRS = [
    os.path.expanduser("~/.local/share/icons"),
    "/usr/local/share/icons",
    "/usr/share/icons",
    "/usr/share/pixmaps",
    "/var/lib/flatpak/exports/share/icons",
    os.path.expanduser("~/.local/share/icons/hicolor"),
    os.path.expanduser("~/.local/share/flatpak/exports/share/icons"),
]

ICON_THEMES = ["hicolor", "Papirus", "Papirus-Dark", "breeze", "breeze-dark",
               "Adwaita", "gnome", "elementary", ""]
ICON_SIZES  = ["scalable", "256x256", "128x128", "96x96", "64x64", "48x48",
               "32x32", "22x22", "16x16"]
ICON_EXTS   = [".svg", ".png", ".xpm"]

# Hard overrides for known bad/weird appids  (lowercase keys)
ICON_OVERRIDES = {
    # Browsers
    "navigator":                "firefox",
    "org.mozilla.firefox":      "firefox",
    "floorp":                   "floorp",
    "ablaze-floorp":            "floorp",
    "librewolf":                "librewolf",
    "google-chrome":            "google-chrome",
    "chromium":                 "chromium",
    "chromium-browser":         "chromium",
    "microsoft-edge":           "microsoft-edge",
    "brave-browser":            "brave-browser",
    "vivaldi":                  "vivaldi",
    "org.gnome.epiphany":       "org.gnome.Epiphany",
    # Terminals
    "kitty":                    "kitty",
    "alacritty":                "Alacritty",
    "foot":                     "foot",
    "wezterm":                  "org.wezfurlong.wezterm",
    "org.wezfurlong.wezterm":   "org.wezfurlong.wezterm",
    "konsole":                  "utilities-terminal",
    "gnome-terminal":           "utilities-terminal",
    "xterm":                    "utilities-terminal",
    "urxvt":                    "utilities-terminal",
    "st":                       "utilities-terminal",
    # Editors / IDEs
    "dev.zed.zed":              "zed",
    "zed":                      "zed",
    "code":                     "visual-studio-code",
    "code - oss":               "code-oss",
    "codium":                   "vscodium",
    "vscodium":                 "vscodium",
    "neovim":                   "nvim",
    "nvim":                     "nvim",
    "vim":                      "vim",
    "gvim":                     "gvim",
    "emacs":                    "emacs",
    "org.gnu.emacs":            "emacs",
    "jetbrains-idea":           "intellij-idea",
    "jetbrains-pycharm":        "pycharm",
    "jetbrains-webstorm":       "webstorm",
    "jetbrains-clion":          "clion",
    # File managers
    "org.gnome.nautilus":       "system-file-manager",
    "org.gnome.files":          "system-file-manager",
    "thunar":                   "org.xfce.thunar",
    "pcmanfm":                  "system-file-manager",
    "pcmanfm-qt":               "system-file-manager",
    "dolphin":                  "system-file-manager",
    "nemo":                     "system-file-manager",
    "ranger":                   "utilities-terminal",
    "yazi":                     "utilities-terminal",
    "lf":                       "utilities-terminal",
    # Chat / Social
    "discord":                  "discord",
    "webcord":                  "webcord",
    "vesktop":                  "discord",
    "legcord":                  "discord",
    "slack":                    "slack",
    "telegram":                 "telegram",
    "org.telegram.desktop":     "telegram",
    "signal":                   "signal-desktop",
    "org.signal.signal":        "signal-desktop",
    "element":                  "element",
    # Media
    "spotify":                  "spotify",
    "vlc":                      "vlc",
    "mpv":                      "mpv",
    "celluloid":                "io.github.celluloid_player.Celluloid",
    "io.github.celluloid_player.celluloid": "io.github.celluloid_player.Celluloid",
    "rhythmbox":                "rhythmbox",
    "audacious":                "audacious",
    "clementine":               "clementine",
    # Graphics
    "gimp":                     "gimp",
    "gimp-2.10":                "gimp",
    "gimp-3.0":                 "gimp",
    "inkscape":                 "inkscape",
    "org.inkscape.inkscape":    "inkscape",
    "krita":                    "krita",
    "org.kde.krita":            "krita",
    "blender":                  "blender",
    # OBS
    "obs":                      "com.obsproject.Studio",
    "com.obsproject.studio":    "com.obsproject.Studio",
    # Gaming
    "steam":                    "steam",
    "heroic":                   "heroic",
    "lutris":                   "lutris",
    # System
    "org.gnome.settings":       "preferences-system",
    "gnome-control-center":     "preferences-system",
    "pavucontrol":              "multimedia-volume-control",
    "org.pulseaudio.pavucontrol": "multimedia-volume-control",
    "nm-connection-editor":     "network-wired",
    "org.gnome.baobab":         "baobab",
    # Office / docs
    "org.gnome.evince":         "evince",
    "evince":                   "evince",
    "zathura":                  "zathura",
    "libreoffice":              "libreoffice-startcenter",
    "libreoffice-writer":       "libreoffice-writer",
    "libreoffice-calc":         "libreoffice-calc",
    "libreoffice-impress":      "libreoffice-impress",
    # Password managers
    "bitwarden":                "bitwarden",
    "1password":                "1password",
}

DISK_CACHE_PATH = os.path.expanduser("~/.cache/mmsg-icons.json")

def _load_disk_cache() -> dict[str, str]:
    try:
        with open(DISK_CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data
    except (OSError, json.JSONDecodeError):
        pass
    return {}

def _save_disk_cache(cache: dict[str, str]) -> None:
    try:
        os.makedirs(os.path.dirname(DISK_CACHE_PATH), exist_ok=True)
        with open(DISK_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass

_icon_cache: dict[str, str] = _load_disk_cache()


def _appid_candidates(appid: str) -> list[str]:
    """Return ordered list of icon-name candidates to try for an appid."""
    key = appid.lower()
    out = []

    # 1. hard override
    if key in ICON_OVERRIDES:
        out.append(ICON_OVERRIDES[key])

    # 2. exact as given (covers "Spotify", "dev.zed.Zed", etc.)
    out.append(appid)

    # 3. lowercase
    out.append(key)

    # 4. last segment of reverse-DNS  (dev.zed.Zed -> Zed, zed)
    parts = appid.split(".")
    if len(parts) > 1:
        out.append(parts[-1])
        out.append(parts[-1].lower())
        # second-to-last too  (com.spotify.Client -> spotify)
        out.append(parts[-2])
        out.append(parts[-2].lower())

    # 5. strip common suffixes/prefixes
    for strip in ("-stable", "-bin", "-git", "-nightly", "-release"):
        if key.endswith(strip):
            out.append(key[: -len(strip)])

    # 6. separator variants
    for src, dst in [("-", "_"), ("_", "-"), (".", "-")]:
        out.append(key.replace(src, dst))

    # de-dup, preserve order
    seen: set[str] = set()
    result = []
    for c in out:
        if c and c not in seen:
            seen.add(c)
            result.append(c)
    return result


def _find_desktop_icon(appid: str) -> str | None:
    """
    Look up the Icon= field in a matching .desktop file.
    This is the most reliable mapping because it's what the app itself declares.
    """
    candidates = _appid_candidates(appid)

    for d in DESKTOP_DIRS:
        if not os.path.isdir(d):
            continue
        for name in candidates:
            for filename in [name + ".desktop", name.lower() + ".desktop"]:
                path = os.path.join(d, filename)
                if os.path.isfile(path):
                    icon = _read_desktop_icon(path)
                    if icon:
                        return icon

    # glob fallback: any .desktop whose filename contains the appid
    key = appid.lower().split(".")[-1]   # just the last segment to avoid too-broad matches
    for d in DESKTOP_DIRS:
        if not os.path.isdir(d):
            continue
        for path in glob.glob(os.path.join(d, f"*{key}*.desktop")):
            icon = _read_desktop_icon(path)
            if icon:
                return icon

    return None


def _read_desktop_icon(path: str) -> str | None:
    try:
        in_entry = False
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line == "[Desktop Entry]":
                    in_entry = True
                elif line.startswith("[") and in_entry:
                    break   # left the [Desktop Entry] section
                elif in_entry and line.startswith("Icon="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return None


def _find_icon_file(icon_name: str) -> str | None:
    """Find the actual file for icon_name, searching theme dirs."""
    if not icon_name:
        return None

    # Already an absolute path
    if os.path.isabs(icon_name) and os.path.isfile(icon_name):
        return icon_name

    for base in ICON_DIRS:
        if not os.path.isdir(base):
            continue
        for theme in ICON_THEMES:
            for size in ICON_SIZES:
                for cat in ("apps", ""):
                    parts = [base]
                    if theme: parts.append(theme)
                    parts.append(size)
                    if cat:   parts.append(cat)
                    folder = os.path.join(*parts)
                    for ext in ICON_EXTS:
                        p = os.path.join(folder, icon_name + ext)
                        if os.path.isfile(p):
                            return p
        # flat pixmaps / root of base
        for ext in ICON_EXTS:
            p = os.path.join(base, icon_name + ext)
            if os.path.isfile(p):
                return p

    # Last resort: recursive glob (slow, only runs if nothing found above)
    for base in ICON_DIRS:
        matches = glob.glob(os.path.join(base, "**", icon_name + ".svg"), recursive=True)
        if not matches:
            matches = glob.glob(os.path.join(base, "**", icon_name + ".png"), recursive=True)
        if matches:
            # prefer scalable then largest size
            matches.sort(key=lambda p: ("scalable" in p, "256" in p, "128" in p), reverse=True)
            return matches[0]

    return None


def resolve_icon(appid: str) -> str:
    """
    Return the best icon path for appid.
    Strategy:
      1. .desktop file lookup  -> gives us the canonical icon name
      2. Search that name in icon theme dirs
      3. If step 1 failed, try appid candidates directly in icon dirs
    Falls back to 'application-x-executable'.
    """
    if not appid:
        return "application-x-executable"

    cache_key = appid.lower()
    if cache_key in _icon_cache:
        return _icon_cache[cache_key]

    result = "application-x-executable"

    # Step 1 + 2: .desktop -> icon name -> path
    icon_name = _find_desktop_icon(appid)
    if icon_name:
        path = _find_icon_file(icon_name)
        if path:
            result = path
        else:
            # icon name is valid but file wasn't found — return the name anyway
            # so eww can try its own theme lookup
            result = icon_name

    # Step 3: try candidates directly as icon names/paths
    if result == "application-x-executable":
        for candidate in _appid_candidates(appid):
            path = _find_icon_file(candidate)
            if path:
                result = path
                break

    _icon_cache[cache_key] = result
    _save_disk_cache(_icon_cache)
    return result



# cached version of resolve_icon, to avoid repeated disk lookups for the same appid
_resolve_icon_uncached = resolve_icon

@lru_cache(maxsize=512)
def cached_icon(appid):
    return _resolve_icon_uncached(appid)


def build_active_tags(data):
    """Return ``{monitor: {active tag indices}}`` from an all-tags event."""
    active = {}
    for entry in data.get("all_tags", []):
        mon = entry.get("monitor", "")
        active[mon] = {
            int(tag.get("index") or 0)
            for tag in entry.get("tags", [])
            if tag.get("is_active")
        }
    return active


def build_state(data, active_tags, remembered, slots, counter):
    """Build the per-monitor client list.

    Mango clears ``tags`` when a window is minimized (it keeps the original
    tagset internally in ``oldtags`` but does not expose it over IPC).  We
    therefore remember each client's last real tags and only list a minimized
    window while one of those tags is active on its monitor.

    ``slots`` keeps a stable bar position per client id.  Mango's stack order
    changes when a minimized window is restored (it is reinserted at the top of
    ``server.clients``), which would otherwise reshuffle the bar.
    """
    clients_by_mon = {}
    seen = set()

    for client in data.get("clients", []):
        cid = client.get("id")
        seen.add(cid)

        if cid not in slots:
            slots[cid] = counter[0]
            counter[0] += 1

        tags = client.get("tags") or []
        if tags and not client.get("is_minimized", False):
            remembered[cid] = tuple(tags)

        mon = client.get("monitor", "")
        if client.get("is_visible", False):
            pass
        elif client.get("is_minimized", False) and not client.get(
            "is_namedscratchpad", False
        ):
            known = remembered.get(cid)
            if known is None:
                # Minimized before eww started: assume the tags currently
                # active on its monitor, then remember that guess.
                known = tuple(sorted(active_tags.get(mon, ())))
                if known:
                    remembered[cid] = known
                client["tags_known"] = False
            else:
                client["tags_known"] = True
            client["tags"] = list(known)

            active = active_tags.get(mon, set())
            if known and active and not (set(known) & active):
                continue
        else:
            continue

        appid = client.get("appid", "") or client.get("app_id", "") or ""
        entry = dict(client)
        entry["icon"] = cached_icon(appid)
        clients_by_mon.setdefault(mon, []).append(entry)

    # Keep the original bar position even if mango reorders its client list.
    for clients in clients_by_mon.values():
        clients.sort(key=lambda entry: slots.get(entry.get("id"), 0))

    # Drop cached tags/slots for clients that no longer exist.
    for cid in list(remembered):
        if cid not in seen:
            del remembered[cid]
    for cid in list(slots):
        if cid not in seen:
            del slots[cid]

    return {"clients": clients_by_mon}


def main():
    clients_proc = subprocess.Popen(
        ["mmsg", "watch", "all-clients"],
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    tags_proc = subprocess.Popen(
        ["mmsg", "watch", "all-tags"],
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    slots, counter = load_slots()

    def shutdown(*_):
        save_slots(slots, counter)
        for proc in (clients_proc, tags_proc):
            try:
                proc.terminate()
            except Exception:
                pass
        # If eww restarted, our stdout pipe is gone; exit immediately instead
        # of lingering as an orphan with live mmsg watchers.
        os._exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    lock = threading.Lock()
    latest_clients = None
    latest_active = {}
    pending = False
    last_event = 0.0
    last_printed = None
    remembered = {}
    last_slot_state = (len(slots), counter[0])

    def emitter():
        nonlocal pending, last_printed, last_slot_state
        while True:
            time.sleep(DEBOUNCE / 2)
            with lock:
                if not pending:
                    continue
                if time.monotonic() - last_event < DEBOUNCE:
                    continue  # burst still ongoing
                data = latest_clients
                active = dict(latest_active)
                pending = False
            if data is None:
                continue
            try:
                out = json.dumps(
                    build_state(data, active, remembered, slots, counter),
                    sort_keys=True,
                )
            except Exception:
                continue
            slot_state = (len(slots), counter[0])
            if slot_state != last_slot_state:
                save_slots(slots, counter)
                last_slot_state = slot_state
            if out != last_printed:
                last_printed = out
                try:
                    print(out, flush=True)
                except (BrokenPipeError, OSError):
                    shutdown()

    threading.Thread(target=emitter, daemon=True).start()

    def stdout_watchdog():
        # eww closes our stdout pipe when it reloads/restarts; without this we
        # would linger as an orphan still holding mmsg watchers open.
        poller = select.poll()
        poller.register(1, select.POLLERR | select.POLLHUP)
        while True:
            if poller.poll(1000):
                shutdown()

    threading.Thread(target=stdout_watchdog, daemon=True).start()

    def read_clients():
        nonlocal latest_clients, pending, last_event
        for line in iter(clients_proc.stdout.readline, ""):
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except Exception:
                continue
            with lock:
                latest_clients = data
                pending = True
                last_event = time.monotonic()

    def read_tags():
        nonlocal latest_active, pending, last_event
        for line in iter(tags_proc.stdout.readline, ""):
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except Exception:
                continue
            with lock:
                latest_active = build_active_tags(data)
                pending = True
                last_event = time.monotonic()

    threading.Thread(target=read_tags, daemon=True).start()
    read_clients()


if __name__ == "__main__":
    main()
