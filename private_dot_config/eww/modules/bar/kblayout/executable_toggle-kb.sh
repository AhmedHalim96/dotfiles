#!/usr/bin/env bash

if pgrep -f wvkbd-mobintl >/dev/null; then
    pkill -f wvkbd-mobintl
else
    setsid wvkbd-mobintl -L 250 --non-exclusive --auto >/dev/null 2>&1 &
fi
