#!/bin/sh
# Install the package sets captured in .repo/packages/.
#
# Runs once per machine. The marker file means a restored machine installs the
# full set, while this machine (already set up) skips on the next apply.
set -u

source_dir="${CHEZMOI_SOURCE_DIR:-$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)}"
pkg_dir="$source_dir/.repo/packages"
marker="$HOME/.local/state/peel-bootstrap/packages.done"

if [ -f "$marker" ]; then
    exit 0
fi

[ -f "$pkg_dir/native.txt" ] || { echo "packages: missing lists in $pkg_dir" >&2; exit 0; }

echo "packages: installing native set"
sudo pacman -S --needed --noconfirm $(tr '\n' ' ' < "$pkg_dir/native.txt") || \
    echo "packages: some native packages failed; continuing" >&2

if ! command -v yay >/dev/null 2>&1; then
    echo "packages: building yay-bin"
    tmp=$(mktemp -d)
    git clone https://aur.archlinux.org/yay-bin.git "$tmp/yay-bin"
    ( cd "$tmp/yay-bin" && makepkg -si --noconfirm )
    rm -rf "$tmp"
fi

if command -v yay >/dev/null 2>&1; then
    echo "packages: installing foreign set"
    yay -S --needed --noconfirm $(tr '\n' ' ' < "$pkg_dir/foreign.txt") || \
        echo "packages: some foreign packages failed; continuing" >&2
else
    echo "packages: yay unavailable, skipping foreign set" >&2
fi

mkdir -p "$(dirname "$marker")"
touch "$marker"
echo "packages: done"
