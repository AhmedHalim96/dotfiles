#!/usr/bin/env bash

# 1. Fallback to mmsg if no arguments are passed (e.g. called from WM binding)
if [[ -n "$1" ]]; then
    pid="$1"
    mid="$2"
    rtitle="$3"
else
    client_json=$(mmsg get focusing-client 2>/dev/null)
    pid=$(echo "$client_json" | jq -r '.pid // empty')
    mid=$(echo "$client_json" | jq -r '.id // empty')
    rtitle=$(echo "$client_json" | jq -r '.title // empty')
fi

# Exit if no valid window is focused
if [[ -z "$pid" || "$pid" == "null" ]]; then
    notify-send "Context Menu" "No active window focused"
    exit 1
fi

# Truncate title for UI display if needed
title="${rtitle:0:10}"

# 2. Define option -> command mappings (MUST use -A for associative array)
declare -A actions=(
    [" maximize"]="mmsg dispatch focusid \"client,${mid}\" && mmsg dispatch togglemaximizescreen"
    ["󰆏 copy title"]="printf '%s' '$rtitle' | wl-copy"
    ["󰒓 process details"]="notify-send 'process info' \"\$(ps -p '$pid' -o pid,user,%cpu,%mem,comm=)\""
    ["󰅖 close window"]="mmsg dispatch focusid \"client,${mid}\" && mmsg dispatch killclient"
    ["󰐥 force kill"]="kill -9 '$pid'"
)

# 3. Define display order in the launcher
order=(
    " maximize"
    "󰆏 copy title"
    "󰒓 process details"
    "󰅖 close window"
    "󰐥 force kill"
)

# 4. Render options via the configured launcher in dmenu mode
choice=$(printf "%s\n" "${order[@]}" | peel launch --dmenu --prompt="" --placeholder="choose an option")

# 5. Execute chosen command
if [[ -n "$choice" && -n "${actions[$choice]}" ]]; then
    eval "${actions[$choice]}"
fi
