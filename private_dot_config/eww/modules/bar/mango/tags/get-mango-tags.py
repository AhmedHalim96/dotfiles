import json
import subprocess
import threading
import time

DEBOUNCE = 0.05  # seconds of quiet before emitting


def build_state(data):
    tags_by_mon = {}
    layout_by_mon = {}
    for entry in data.get("all_tags", []):
        mon = entry.get("monitor", "")
        tags = entry.get("tags", [])
        tags_by_mon[mon] = tags
        active_sym = "T"
        for tag in tags:
            if tag.get("is_active", False):
                active_sym = tag.get("layout", "T")
                break
        layout_by_mon[mon] = active_sym
    return {"tags": tags_by_mon, "active_layout": layout_by_mon}


def main():
    proc = subprocess.Popen(
        ["mmsg", "watch", "all-tags"],
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    lock = threading.Lock()
    pending = None
    last_event = 0.0
    last_printed = None

    def emitter():
        nonlocal pending, last_printed
        while True:
            time.sleep(DEBOUNCE / 2)
            with lock:
                if pending is None:
                    continue
                if time.monotonic() - last_event < DEBOUNCE:
                    continue  # burst still ongoing
                state, pending = pending, None
            out = json.dumps(state, sort_keys=True)
            if out != last_printed:
                last_printed = out
                print(out, flush=True)

    threading.Thread(target=emitter, daemon=True).start()

    for line in iter(proc.stdout.readline, ""):
        if not line.strip():
            continue
        try:
            state = build_state(json.loads(line))
        except Exception:
            continue
        with lock:
            pending = state
            last_event = time.monotonic()


if __name__ == "__main__":
    main()
