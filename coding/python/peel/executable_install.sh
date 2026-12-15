#!/usr/bin/env zsh
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"

# Respect ZDOTDIR if set, otherwise default to ~/.config/zsh for minimal setups
ZSH_DIR="${ZDOTDIR:-$HOME/.config/zsh}"
COMP_DIR="$ZSH_DIR/completions"

echo "$REPO_DIR"

echo "==> Setting up peel..."

# Ensure target directories exist
mkdir -p "$BIN_DIR"
mkdir -p "$APP_DIR"
mkdir -p "$COMP_DIR"

# Install peel in editable mode (-e)
echo "==> Installing peel CLI..."
# echo which pip is being used
echo "Using pip from: $(which pip)"
pipx install -e "$REPO_DIR"

# Install Zsh completion
echo "==> Linking Zsh completion to $COMP_DIR..."
if [[ -f "$REPO_DIR/completions/_peel" ]]; then
  echo "==> Found Zsh completion script. Linking..."
    ln -sf "$REPO_DIR/completions/_peel" "$COMP_DIR/_peel"

    # Locate .zshrc (either in ZDOTDIR or fallback to $HOME)
    ZSHRC="$ZSH_DIR/.zshrc"
    if [[ ! -f "$ZSHRC" && -z "$ZDOTDIR" ]]; then
        ZSHRC="$HOME/.zshrc"
    fi

    if [[ -f "$ZSHRC" ]]; then
        if ! grep -q "completions" "$ZSHRC"; then
            echo -e "\n# Peel Zsh completion" >> "$ZSHRC"
            if [[ -n "$ZDOTDIR" ]]; then
                echo 'fpath=($ZDOTDIR/completions $fpath)' >> "$ZSHRC"
            else
                echo "fpath=($COMP_DIR \$fpath)" >> "$ZSHRC"
            fi
            echo 'autoload -U compinit && compinit' >> "$ZSHRC"
            echo "Added fpath configuration to $ZSHRC"
        fi
    fi
fi

echo "==> Installation complete! Run 'autoload -U compinit && compinit' or restart your shell."
