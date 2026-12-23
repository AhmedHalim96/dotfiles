#!/usr/bin/env bash
# Install the unified Peel Settings app and peel CLI in editable mode.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ZSH_DIR="${ZDOTDIR:-$HOME/.config/zsh}"
COMP_DIR="$ZSH_DIR/completions"

if ! command -v pipx >/dev/null 2>&1; then
    echo "pipx is required: https://pipx.pypa.io/" >&2
    exit 1
fi

echo "==> Installing peel (editable) from $REPO_DIR..."
if ! pipx install --editable "$REPO_DIR" --force; then
    # Older pipx/uv installs can fail to replace an existing venv in place.
    echo "==> Replacing existing peel installation..."
    pipx uninstall peel >/dev/null 2>&1 || true
    pipx install --editable "$REPO_DIR"
fi

echo "==> Linking Zsh completion..."
if [[ -f "$REPO_DIR/completions/_peel" ]]; then
    mkdir -p "$COMP_DIR"
    ln -sf "$REPO_DIR/completions/_peel" "$COMP_DIR/_peel"
fi

echo "==> Installing application icon..."
ICON_SRC="$REPO_DIR/peelui/assets/hicolor"
ICON_DEST="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"
if [[ -d "$ICON_SRC" ]]; then
    while IFS= read -r -d '' icon; do
        rel="${icon#"$ICON_SRC"/}"
        install -Dm644 "$icon" "$ICON_DEST/$rel"
    done < <(find "$ICON_SRC" -type f -name '*.png' -print0)
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -f -t "$ICON_DEST" >/dev/null 2>&1 || true
    fi
fi

echo "==> Done. Open Peel Settings with: peel settings"
