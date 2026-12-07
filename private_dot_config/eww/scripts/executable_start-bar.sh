#!/bin/bash
# Start the bar, then briefly show the control center so the embedded
# systray registers the StatusNotifier host and tray apps latch on.
set -u

# Make sure the eww daemon is up and reachable before touching any windows.
if ! eww ping >/dev/null 2>&1; then
    eww daemon >/dev/null 2>&1 || true
    for _ in $(seq 1 50); do
        eww ping >/dev/null 2>&1 && break
        sleep 0.1
    done
fi

eww open-many bar_0 bar_1

# Show the control center on eDP-1 (monitor 0) so its systray widget
# registers the DBus host, then dismiss it after 10 seconds. The host
# registration persists for the lifetime of the eww daemon.
eww update cc_page_index=0
eww open cc_popup_0
sleep 10
eww close cc_popup_0 2>/dev/null || true
