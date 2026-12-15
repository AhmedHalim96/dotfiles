#!/bin/sh
# Regenerate every Peel-owned output after dotfiles land.
#
# Hooks are skipped: they restart eww/SDDM, which must never happen during an
# unattended apply. The bar picks up the new files on its next start.
set -u

peel="$HOME/.config/peel-settings"
[ -f "$peel/gen_config.py" ] || { echo "peel-sync: peel-settings not present, skipped"; exit 0; }

if python3 "$peel/gen_config.py" --skip-hooks --no-system-commit; then
    echo "peel-sync: regenerated generated outputs"
else
    echo "peel-sync: regeneration failed" >&2
fi

# Desktop files that Peel owns but that live outside the generated set.
for unit in peel-lock.service peel-wallpaper.path peel-wallpaper.service; do
    [ -f "$HOME/.config/systemd/user/$unit" ] || echo "peel-sync: warning: $unit missing" >&2
done
