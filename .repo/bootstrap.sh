#!/bin/sh
# Restore a fresh Arch install from this chezmoi source tree.
#
#   git clone https://github.com/AhmedHalim96/dotfiles.git ~/.local/share/chezmoi
#   ~/.local/share/chezmoi/.repo/bootstrap.sh
#
# The script is safe to re-run: every step checks before it acts.
set -eu

REPO_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
CONFIG_DIR="$HOME/.config/chezmoi"
CONFIG_FILE="$CONFIG_DIR/chezmoi.json"
KEY_FILE="$CONFIG_DIR/key.txt"

say() { printf '\n==> %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }

[ -f /etc/arch-release ] || {
    echo "bootstrap: this script only supports Arch Linux" >&2
    exit 1
}

if [ ! -d "$REPO_DIR/.repo" ]; then
    echo "bootstrap: run this from inside the dotfiles repo" >&2
    exit 1
fi

# --- 1. Minimal tooling ----------------------------------------------------
missing=""
for pkg in chezmoi age git; do
    pacman -Q "$pkg" >/dev/null 2>&1 || missing="$missing $pkg"
done
if [ -n "$missing" ]; then
    say "installing$missing"
    sudo pacman -S --needed --noconfirm $missing
fi

# --- 2. age identity -------------------------------------------------------
if [ ! -f "$KEY_FILE" ]; then
    warn "no age identity at $KEY_FILE"
    warn "restore it from Bitwarden (secure note: 'chezmoi age key'), then re-run:"
    warn "  mkdir -p '$CONFIG_DIR' && install -m 600 <key-file> '$KEY_FILE'"
    exit 1
fi
chmod 600 "$KEY_FILE"

# --- 3. chezmoi config -----------------------------------------------------
mkdir -p "$CONFIG_DIR"
if [ ! -f "$CONFIG_FILE" ]; then
    # The recipient is derived from the identity, so re-encrypting on sync
    # works without extra setup.
    recipient=$(age-keygen -y "$KEY_FILE" 2>/dev/null || true)
    if [ -z "$recipient" ]; then
        echo "bootstrap: could not derive an age recipient from $KEY_FILE" >&2
        exit 1
    fi
    say "writing $CONFIG_FILE"
    cat > "$CONFIG_FILE" <<EOF
{
  "sourceDir": "$REPO_DIR",
  "destDir": "$HOME",
  "encryption": "age",
  "age": { "identity": "$KEY_FILE", "recipient": "$recipient" },
  "git": { "autoadd": true, "autocommit": true, "autopush": true }
}
EOF
else
    say "keeping existing $CONFIG_FILE"
fi

# --- 4. Apply --------------------------------------------------------------
# Packages, fonts and language tooling are installed by the run_once and
# run_onchange scripts stored in .chezmoiscripts/.
say "applying dotfiles"
chezmoi apply --keep-going

# --- 5. Root helper (SDDM theme, Limine, system units) ---------------------
helper="$HOME/.config/peel-settings/system/install-root-helper.sh"
if [ -x "$helper" ]; then
    say "installing the fixed-scope root helper"
    sudo "$helper"
else
    warn "root helper not found at $helper"
fi

# --- 6. Login shell --------------------------------------------------------
if [ -x /usr/bin/zsh ] && [ "${SHELL:-}" != "/usr/bin/zsh" ]; then
    say "setting login shell to zsh"
    sudo chsh -s /usr/bin/zsh "$(id -un)" || warn "could not change login shell"
fi

# --- 7. User units ---------------------------------------------------------
# Enable only; starting a compositor session from a TTY would fail.
if systemctl --user show-environment >/dev/null 2>&1; then
    say "enabling user units"
    for unit in \
        chezmoi-sync.timer \
        eww-bar.service \
        gallery-manager.service \
        timer-daemon.service \
        swaync.service \
        peel-wallpaper.path \
        peel-lock.service
    do
        systemctl --user enable "$unit" 2>/dev/null || warn "could not enable $unit"
    done
else
    warn "no user systemd session; enable units after logging in:"
    warn "  systemctl --user enable --now chezmoi-sync.timer eww-bar.service"
fi

# --- Done ------------------------------------------------------------------
cat <<'EOF'

Restore complete.

Next:
  1. Log out and back in (or reboot) so the session picks up the new theme,
     bar and default applications.
  2. Verify fonts:   fc-match 'FiraCode Nerd Font Mono'
  3. Verify defaults: xdg-mime query default text/html
  4. Check the timer: systemctl --user list-timers chezmoi-sync.timer
EOF
