#!/bin/sh
# Nerd Fonts come from official packages; only two custom faces live in git.
set -u

packages="ttf-firacode-nerd ttf-cascadia-code-nerd ttf-ubuntu-nerd
ttf-ubuntu-mono-nerd ttf-jetbrains-mono-nerd ttf-iosevka-nerd
ttf-ubuntu-font-family otf-font-awesome"

missing=""
for pkg in $packages; do
    pacman -Q "$pkg" >/dev/null 2>&1 || missing="$missing $pkg"
done

if [ -n "$missing" ]; then
    if [ -t 0 ]; then
        echo "fonts: installing$missing"
        sudo pacman -S --needed --noconfirm $missing || echo "fonts: install failed" >&2
    else
        echo "fonts: missing$missing (no TTY, install manually)" >&2
    fi
fi

if command -v fc-cache >/dev/null 2>&1; then
    fc-cache -f >/dev/null 2>&1 || true
fi

echo "fonts: resolving"
for family in "FiraCode Nerd Font Mono" "Ubuntu" "Iosevka Nerd Font" "JetBrainsMono Nerd Font"; do
    printf '  %-26s %s\n' "$family" "$(fc-match -f '%{file}' "$family" 2>/dev/null)"
done
