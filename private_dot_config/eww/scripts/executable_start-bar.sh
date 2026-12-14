#!/bin/bash
# Open the bar windows. When invoked by eww-bar.service (EWW_SUPERVISED=1),
# systemd owns the daemon; never spawn a second one from here.
set -u

wait_for_daemon() {
    local tries="${1:-50}"
    for _ in $(seq 1 "$tries"); do
        eww ping >/dev/null 2>&1 && return 0
        sleep 0.1
    done
    return 1
}

if [ "${EWW_SUPERVISED:-0}" = "1" ]; then
    if ! wait_for_daemon 100; then
        echo "eww daemon did not answer; supervised start is failing" >&2
        exit 1
    fi
    exec eww open-many bar_0 bar_1
fi

# Standalone fallback (manual start or the old Mango path).
if ! eww ping >/dev/null 2>&1; then
    eww daemon >/dev/null 2>&1 || true
    wait_for_daemon 50 || true
fi

eww open-many bar_0 bar_1
