#!/usr/bin/env bash
# One-time privileged setup for Peel Settings' SDDM and Limine integration.
#
#   sudo ~/.config/peel-settings/system/install-root-helper.sh
#
# The app writes only to ~/.local/share/peel-settings/system/. This script
# installs a fixed-scope root helper and a systemd path unit that mirrors those
# files into /usr/share/sddm and /boot/EFI/limine. Later palette or wallpaper
# changes are applied without another password prompt.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this once with sudo: sudo $0" >&2
    exit 1
fi

SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
HELPER_DIR=/usr/local/lib/peel-settings
THEME_DIR=/usr/share/sddm/themes/peel-astronaut
ASTRO_DIR=/usr/share/sddm/themes/sddm-astronaut-theme

if [ ! -f "$ASTRO_DIR/Main.qml" ]; then
    echo "The sddm-astronaut-theme package is required: $ASTRO_DIR" >&2
    exit 1
fi

install -d -m 0755 "$HELPER_DIR"
install -m 0755 "$SOURCE_DIR/peel-system-sync.py" "$HELPER_DIR/peel-system-sync"
install -m 0644 "$SOURCE_DIR/peel-system-sync.service" /etc/systemd/system/
install -m 0644 "$SOURCE_DIR/peel-system-sync.path" /etc/systemd/system/

# Seed the theme's static files. Runtime palette/wallpaper files are written by
# the helper, never by this installer.
install -d -m 0755 "$THEME_DIR"
for item in Main.qml Components Assets Fonts LICENSE; do
    if [ -d "$ASTRO_DIR/$item" ]; then
        cp -a "$ASTRO_DIR/$item" "$THEME_DIR/"
    elif [ -f "$ASTRO_DIR/$item" ]; then
        cp -a "$ASTRO_DIR/$item" "$THEME_DIR/"
    fi
done

systemctl daemon-reload
systemctl reset-failed peel-system-sync.service peel-system-sync.path 2>/dev/null || true
systemctl enable peel-system-sync.path
systemctl restart peel-system-sync.path

# Apply the latest staged revision now, if the user has already pressed Apply.
if [ -f /home/ahmed/.local/share/peel-settings/system/ready ]; then
    systemctl reset-failed peel-system-sync.service 2>/dev/null || true
    systemctl start peel-system-sync.service || true
fi

echo "Installed Peel system sync."
echo "  helper:  $HELPER_DIR/peel-system-sync"
echo "  theme:   $THEME_DIR"
echo "  watcher: systemctl status peel-system-sync.path"
