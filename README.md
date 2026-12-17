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
| `dot_config/` | Hand-written configs (`mango`, `eww`, `kitty`, `fuzzel`, `nvim`, `yazi`, `gtk-3.0`, `gtk-4.0`, `rofi`, `swaync`, `gtklock`, `zsh`, ...) |
| `dot_local/bin/` | Hand-written scripts kept after the 5-month usage audit |
| `coding/` | Editable project sources (`peel`, `yt-dlp-helper`) |

`README.md` is documentation only: it is listed in `.chezmoiignore`, so it is
never copied into `$HOME`.

## Ownership rules

One owner per path, no exceptions:

- **chezmoi**: hand-written config, scripts, project sources.
- **Peel Settings** (`~/.config/peel-settings`): generated outputs. The full
  path list lives in `.chezmoiignore` and `peelgen/outputs.py`. This includes
  the generated `~/.local/share/themes/Peel-Dark/` theme tree and the
  libadwaita bridge `~/.config/gtk-4.0/peel-gtk.css`. The generated Kvantum
  theme `~/.config/Kvantum/Peel/` and the `theme=Peel` selection in
  `~/.config/Kvantum/kvantum.kvconfig` are also Peel-owned. The hand-written
  `~/.config/gtk-3.0/gtk.css` (VTE padding) and `~/.config/gtk-4.0/gtk.css` /
  `gtk-dark.css` (just importing the bridge) are tracked here; Sweet-Dark stays
  installed as an unmanaged fallback theme, as do the hand-written
  `qt5ct.conf`/`qt6ct.conf` style choices and any unmarked Kvantum theme
  directories.
- **Root helper** (`/usr/local/lib/peel-settings`): `/etc/sddm.conf`, the
  SDDM theme, Limine entries, system units. Never written by chezmoi.
- **age**: secrets (`rofi-spotify` credentials, notification tokens).

Scripts never restart Floorp or SDDM. Theme changes show up at the next
launch, logout or reboot.

## What the 4-hour sync captures

`chezmoi-sync` (user timer at 00:00, 04:00, 08:00, 12:00, 16:00 and 20:00,
with `Persistent=true` to catch a missed slot) only ever copies `$HOME` → repo;
it never overwrites live files.

1. `chezmoi re-add` refreshes every tracked file, including re-encrypting
   changed secrets.
2. New hand-written files under the roots listed in the script (`mango`,
   `kitty`, `eww`, `fuzzel`, `nvim`, `yazi`, `mpv`, `btop`, `zsh`, `local/bin`,
   `peel-settings`, ...) are added automatically. New directories are walked;
   symlinks and `.chezmoiignore` matches are skipped, and regular files over
   1 MiB are refused. Files flagged by chezmoi's secret scanner are left
   unmanaged and reported, because this repo is public — encrypt those by
   hand.
3. `pacman -Qqen` / `-Qqem` refresh `native.txt` and `foreign.txt`.
4. Anything left is committed and pushed.

Deletions are never propagated automatically: `re-add` skips missing files, so
a file removed from `$HOME` stays in the repo until you run
`chezmoi forget --force <path>`.

## Package lists

`native.txt` / `foreign.txt` are refreshed on every `chezmoi-sync` run, so a
restore matches what is installed at that moment. `tools.txt` records *why*
each frequent CLI tool is in the set.

## Fonts

Nerd Fonts come from official packages (`ttf-*-nerd`). Only two custom faces
are tracked: `GrapeNuts-Regular.ttf` and `Icomoon-Feather.ttf`.
