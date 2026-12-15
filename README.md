# dotfiles

chezmoi source state for this Arch + MangoWM machine. Everything hand-written
lives here; generated theme output is owned by Peel Settings and is never
committed.

## Restore a fresh machine

```sh
git clone https://github.com/AhmedHalim96/dotfiles.git ~/.local/share/chezmoi
~/.local/share/chezmoi/.repo/bootstrap.sh
```

Before the first run, put the age identity from Bitwarden (secure note
`chezmoi age key`) at `~/.config/chezmoi/key.txt` with mode `600`. Encrypted
files cannot be restored without it.

`bootstrap.sh` installs `chezmoi`, `age` and `git`, writes the chezmoi config,
applies the tree, installs the SDDM/Limine root helper, switches the login
shell to zsh and enables the user units. It is safe to re-run.

## Layout

| Path | Contents |
| --- | --- |
| `.chezmoiscripts/` | Restore steps: packages, tools, symlinks, MIME, fonts, Peel regeneration |
| `.repo/packages/` | `native.txt`, `foreign.txt`, `non-pacman.txt`, `tools.txt` |
| `.repo/bin/links.txt` | `~/.local/bin` symlinks that cannot be files |
| `.repo/bootstrap.sh` | Restore entry point |
| `dot_config/` | Hand-written configs (`mango`, `eww`, `kitty`, `fuzzel`, `nvim`, `yazi`, `rofi`, `swaync`, `gtklock`, `zsh`, ...) |
| `dot_local/bin/` | Hand-written scripts kept after the 5-month usage audit |
| `coding/` | Editable project sources (`peel`, `yt-dlp-helper`) |

`README.md` is documentation only: it is listed in `.chezmoiignore`, so it is
never copied into `$HOME`.

## Ownership rules

One owner per path, no exceptions:

- **chezmoi**: hand-written config, scripts, project sources.
- **Peel Settings** (`~/.config/peel-settings`): generated outputs. The full
  path list lives in `.chezmoiignore` and `peelgen/outputs.py`.
- **Root helper** (`/usr/local/lib/peel-settings`): `/etc/sddm.conf`, the
  SDDM theme, Limine entries, system units. Never written by chezmoi.
- **age**: secrets (`rofi-spotify` credentials, notification tokens).

Scripts never restart Floorp or SDDM. Theme changes show up at the next
launch, logout or reboot.

## Package lists

`native.txt` / `foreign.txt` are refreshed on every `chezmoi-sync` run, so a
restore matches what is installed at that moment. `tools.txt` records *why*
each frequent CLI tool is in the set.

## Fonts

Nerd Fonts come from official packages (`ttf-*-nerd`). Only two custom faces
are tracked: `GrapeNuts-Regular.ttf` and `Icomoon-Feather.ttf`.
