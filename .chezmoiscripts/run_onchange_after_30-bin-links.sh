#!/bin/sh
# Recreate the ~/.local/bin symlinks that are not files chezmoi can own.
# Safe to run repeatedly: only writes when the link is missing or wrong.
set -u

source_dir="${CHEZMOI_SOURCE_DIR:-$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)}"
spec="$source_dir/.repo/bin/links.txt"
bin_dir="$HOME/.local/bin"

[ -f "$spec" ] || { echo "bin-links: missing $spec" >&2; exit 0; }
mkdir -p "$bin_dir"

skipped=0
created=0
while IFS='|' read -r name target why; do
    case "$name" in ''|\#*) continue ;; esac
    expanded=$(printf '%s' "$target" | sed "s|^~|$HOME|")
    if [ ! -e "$expanded" ]; then
        printf 'bin-links: skip %-14s (%s not installed)\n' "$name" "${why:-missing target}"
        skipped=$((skipped + 1))
        continue
    fi
    if [ -L "$bin_dir/$name" ] && [ "$(readlink "$bin_dir/$name")" = "$expanded" ]; then
        continue
    fi
    if [ -e "$bin_dir/$name" ] && [ ! -L "$bin_dir/$name" ]; then
        printf 'bin-links: keep %-14s (real file, not replacing)\n' "$name"
        continue
    fi
    ln -sfn "$expanded" "$bin_dir/$name"
    created=$((created + 1))
done < "$spec"

echo "bin-links: $created created/updated, $skipped skipped"
