#!/usr/bin/env bash
# Guided fresh-Arch installer for Peel Settings / the dotfiles.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
AGE_KEY="$HOME/.config/chezmoi/key.txt"
DRY_RUN=0
ASSUME_YES=0
SKIP_DOTFILES=0

if [[ -t 1 ]]; then
    BOLD=$'\033[1m'
    DIM=$'\033[2m'
    RED=$'\033[31m'
    GREEN=$'\033[32m'
    YELLOW=$'\033[33m'
    CYAN=$'\033[36m'
    RESET=$'\033[0m'
else
    BOLD=""
    DIM=""
    RED=""
    GREEN=""
    YELLOW=""
    CYAN=""
    RESET=""
fi

section() { printf '\n%s==> %s%s\n' "$BOLD$CYAN" "$*" "$RESET"; }
ok() { printf '  %s✓%s %s\n' "$GREEN" "$RESET" "$*"; }
warn() { printf '  %s!%s %s\n' "$YELLOW" "$RESET" "$*" >&2; }
die() { printf '\n%serror:%s %s\n' "$RED" "$RESET" "$*" >&2; exit 1; }

usage() {
    cat <<'EOF'
Peel Arch bootstrap — guided setup for a fresh Arch Linux machine.

Usage:
  bootstrap-arch.sh [options]

The script checks the machine, offers to save the chezmoi age key, lets you
preview the plan, then runs:

  python3 -m peel bootstrap --distro arch [options]

Options:
  --dry-run            Run the plan without changing the machine.
  -y, --yes            Skip the menu and run the install non-interactively.
  --age-key PATH       chezmoi age identity (default: ~/.config/chezmoi/key.txt).
  -h, --help           Show this help.

All other flags are passed through to `peel bootstrap`, for example:
  --dotfiles-url URL  --dotfiles-dir DIR  --settings PATH  --repo-dir DIR
  --skip-packages     --skip-foreign      --core-only       --skip-dotfiles
  --skip-post-scripts --skip-peel         --skip-generate
  --skip-root-helper  --skip-services     --skip-shell

The guided flow expects to be run from a clone of the dotfiles:
  git clone https://github.com/AhmedHalim96/dotfiles.git ~/.local/share/chezmoi
  ~/.local/share/chezmoi/private_dot_config/peel-settings/executable_bootstrap-arch.sh
EOF
}

ARGS=("$@")
i=0
while (( i < ${#ARGS[@]} )); do
    arg="${ARGS[$i]}"
    case "$arg" in
        -h|--help)
            usage
            exit 0
            ;;
        --dry-run)
            DRY_RUN=1
            ;;
        -y|--yes)
            ASSUME_YES=1
            ;;
        --skip-dotfiles)
            SKIP_DOTFILES=1
            ;;
        --age-key)
            i=$((i + 1))
            (( i < ${#ARGS[@]} )) || die "--age-key requires a path"
            AGE_KEY="${ARGS[$i]}"
            ;;
        --age-key=*)
            AGE_KEY="${arg#*=}"
            ;;
    esac
    i=$((i + 1))
done

# Expand a leading "~/" the same way the Python bootstrap does.
AGE_KEY="${AGE_KEY/#\~\//$HOME/}"

printf '%s' "$BOLD"
cat <<'EOF'
  +----------------------------------------------+
  |          Peel - fresh Arch setup             |
  +----------------------------------------------+
EOF
printf '%s' "$RESET"
printf '  %sDotfiles + packages + Peel + desktop config%s\n\n' "$DIM" "$RESET"

# ---- preflight ------------------------------------------------------------

if (( EUID == 0 )); then
    die "Do not run this script as root. Run it as your normal user; sudo is used only when needed."
fi

os_id="$(awk -F= '$1 == "ID" { gsub(/"/, "", $2); print $2; exit }' /etc/os-release 2>/dev/null || true)"
os_like="$(awk -F= '$1 == "ID_LIKE" { gsub(/"/, "", $2); print $2; exit }' /etc/os-release 2>/dev/null || true)"
if [[ "$os_id" != "arch" && " $os_like " != *" arch "* ]]; then
    die "This script targets Arch Linux (detected '${os_id:-unknown}'). For other distros run 'python3 -m peel bootstrap --distro <family>' directly."
fi

REPO_DIR=""
for candidate in \
    "$SCRIPT_DIR" \
    "$HOME/.local/share/chezmoi/private_dot_config/peel-settings" \
    "$HOME/.config/peel-settings"
do
    if [[ -f "$candidate/peel/bootstrap/engine.py" && -f "$candidate/settings.json" ]]; then
        REPO_DIR="$candidate"
        break
    fi
done
if [[ -z "$REPO_DIR" ]]; then
    die "Peel Settings checkout not found. Clone the dotfiles first:
  git clone https://github.com/AhmedHalim96/dotfiles.git ~/.local/share/chezmoi
then re-run this script from the checkout."
fi

if ! command -v python3 >/dev/null 2>&1; then
    if (( DRY_RUN == 1 )); then
        die "python3 is required. Install it first with: sudo pacman -S --needed python"
    fi
    section "Installing Python"
    command -v sudo >/dev/null 2>&1 || die "sudo is required to install python."
    sudo pacman -S --needed --noconfirm python
fi

if (( DRY_RUN == 0 )); then
    if ! command -v sudo >/dev/null 2>&1; then
        die "sudo is required for package, root-helper and shell steps. Configure sudo for this user and re-run."
    fi
    section "Sudo access"
    printf '  %sThe installer may ask for your password once, then keeps using sudo.%s\n' "$DIM" "$RESET"
    sudo -v
    ok "sudo is ready"
fi

# ---- age key --------------------------------------------------------------

if (( SKIP_DOTFILES == 0 )); then
    section "Chezmoi age key"
    if [[ -s "$AGE_KEY" ]]; then
        ok "Using age identity at $AGE_KEY"
    else
        printf '  Encrypted dotfiles need the age identity from Bitwarden\n'
        printf '  (secure note: %scheezmoi age key%s).\n' "$BOLD" "$RESET"
        if [[ -t 0 ]]; then
            printf '  Paste age secret key (hidden, empty to skip): '
            IFS= read -rs age_secret || true
            printf '\n'
            if [[ -n "$age_secret" ]]; then
                age_secret="${age_secret//$'\r'/}"
                if [[ "$age_secret" != AGE-SECRET-KEY-* ]]; then
                    warn "That does not look like an age secret key (expected AGE-SECRET-KEY-...)."
                    printf '  Save it anyway and let bootstrap validate it? [y/N] '
                    read -r answer || answer=""
                    [[ "$answer" =~ ^[Yy]$ ]] || die "Cancelled; no age key was written."
                fi
                mkdir -p -- "$(dirname -- "$AGE_KEY")"
                (
                    umask 077
                    printf '%s\n' "$age_secret" > "$AGE_KEY"
                )
                chmod 600 "$AGE_KEY"
                age_secret=""
                ok "Saved age identity to $AGE_KEY (mode 600)"
            else
                warn "No age key entered. Bootstrap will stop if the dotfiles contain encrypted files."
            fi
        else
            warn "No age key at $AGE_KEY and stdin is not a terminal."
        fi
    fi
fi

# ---- choose action --------------------------------------------------------

MODE=""
if (( DRY_RUN == 1 )); then
    MODE="dry"
elif (( ASSUME_YES == 1 )); then
    MODE="install"
else
    if [[ ! -t 0 ]]; then
        die "stdin is not a terminal. Pass --dry-run or --yes, or run interactively."
    fi
    section "Choose an action"
    cat <<'EOF'
  1) Preview the plan (dry run, recommended)
  2) Install / restore this Arch system
  3) Quit
EOF
    read -rp "  Select [1-3] (default: 1): " choice || choice=1
    case "${choice:-1}" in
        1) MODE="dry" ;;
        2) MODE="install" ;;
        3|q|Q|quit|Quit) printf '  Cancelled.\n'; exit 0 ;;
        *) die "Invalid choice: $choice" ;;
    esac
fi

if [[ "$MODE" == "dry" ]]; then
    RUN_ARGS=("${ARGS[@]}" --distro arch --dry-run)
else
    RUN_ARGS=("${ARGS[@]}" --distro arch)
fi

section "Running peel bootstrap"
if [[ "$MODE" == "dry" ]]; then
    printf '  %sPreview only — no system changes will be made.%s\n' "$DIM" "$RESET"
fi
printf '  Checkout: %s\n\n' "$REPO_DIR"

set +e
PYTHONPATH="$REPO_DIR${PYTHONPATH:+:$PYTHONPATH}" \
    python3 -m peel bootstrap "${RUN_ARGS[@]}"
status=$?
set -e

if (( status != 0 )); then
    printf '\n%serror:%s Bootstrap failed (exit %d). Fix the issue above and re-run this script; it is safe to re-run.\n' \
        "$RED" "$RESET" "$status" >&2
    exit "$status"
fi

if [[ "$MODE" == "dry" ]]; then
    section "Preview complete"
    ok "No changes were made."
    printf '  Run this script again and choose option 2 to install.\n'
else
    section "All done"
    ok "Peel bootstrap finished."
    printf '\n  Next steps:\n'
    printf '    1. Log out and back in (or reboot)\n'
    printf '    2. Run: peel doctor\n'
    printf '    3. Open: peel settings\n'
fi
