#!/bin/sh
# Tool installs that are not plain pacman packages.
#
# Order matters: this runs after dotfiles are applied, so the editable project
# sources (~/.config/peel-settings, ~/coding/yt-dlp-helper) already exist.
set -u

source_dir="${CHEZMOI_SOURCE_DIR:-$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)}"
marker="$HOME/.local/state/peel-bootstrap/python-tools.done"
[ -f "$marker" ] && exit 0

say() { printf 'tools: %s\n' "$*"; }

# --- pipx ----------------------------------------------------------------
if command -v pipx >/dev/null 2>&1; then
    have=$(pipx list --short 2>/dev/null | awk '{print $1}')

    if ! printf '%s\n' "$have" | grep -qx peel; then
        if [ -d "$HOME/.config/peel-settings" ]; then
            say "pipx install --editable peel"
            pipx install --editable "$HOME/.config/peel-settings" || say "peel install failed"
        else
            say "peel source missing, skipped"
        fi
    fi

    for tool in bt-dualboot throttnux; do
        if ! printf '%s\n' "$have" | grep -qx "$tool"; then
            say "pipx install $tool"
            pipx install "$tool" || say "$tool install failed"
        fi
    done
else
    say "pipx missing, skipped python tools"
fi

# --- uv ----------------------------------------------------------------
if command -v uv >/dev/null 2>&1; then
    if ! uv tool list 2>/dev/null | grep -q '^tikorgzo'; then
        say "uv tool install tikorgzo"
        uv tool install tikorgzo || say "tikorgzo install failed"
    fi
fi

# --- yt-dlp helper (editable venv, target of the ytdl-helper symlink) ---
helper="$HOME/coding/yt-dlp-helper"
if [ -d "$helper" ]; then
    if [ ! -x "$helper/.venv/bin/ytdlp-helper" ]; then
        say "building yt-dlp-helper venv"
        python3 -m venv "$helper/.venv" && \
            "$helper/.venv/bin/pip" install --quiet --editable "$helper" || \
            say "yt-dlp-helper venv build failed"
    fi
fi

# --- node -----------------------------------------------------------------
if command -v npm >/dev/null 2>&1; then
    for pkg in @google/gemini-cli pnpm; do
        if ! npm ls -g --depth=0 "$pkg" >/dev/null 2>&1; then
            say "npm -g $pkg"
            npm install -g "$pkg" || say "$pkg install failed"
        fi
    done
fi

# --- rust -----------------------------------------------------------------
if command -v rustup >/dev/null 2>&1; then
    for tc in stable nightly; do
        rustup toolchain list | grep -q "^$tc" || rustup toolchain install "$tc" -c rust-analyzer
    done
fi

mkdir -p "$(dirname "$marker")"
touch "$marker"
say "done"
