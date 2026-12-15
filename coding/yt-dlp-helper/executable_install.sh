#!/usr/bin/env bash
set -e

# 1. Get the absolute path of the directory where this script lives
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$PROJECT_DIR/.venv"
BIN_LINK="$HOME/.local/bin/ytdl-helper"

echo "👉 1. Creating local Virtual Environment at $VENV_DIR (like node_modules)..."
python3 -m venv "$VENV_DIR"

echo "👉 2. Installing dependencies and package locally..."
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install -e "$PROJECT_DIR"

echo "👉 3. Symlinking CLI executable to $BIN_LINK..."
if [ -w $(dirname "$BIN_LINK") ]; then
    ln -sf "$VENV_DIR/bin/ytdlp-helper" "$BIN_LINK"
else
    echo "⚠️ Requiring sudo permissions to link binary to $BIN_LINK"
    sudo ln -sf "$VENV_DIR/bin/ytdlp-helper" "$BIN_LINK"
fi

echo "🎉 Installed! The global command now points directly to your project folder."
