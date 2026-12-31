# Peel Settings

One GTK4/libadwaita control center and `peel` CLI for the Mango session. It
edits a single `settings.json` and renders that one shared palette into
generated fragments for every part of the desktop:

```
~/.config/eww/modules/bar/_generated_tokens.scss
~/.config/eww/modules/bar/_settings.generated.yuck
~/.config/eww/modules/bar/_windows.generated.yuck
~/.config/mango/conf.d/peel.conf
~/.config/mango/conf.d/peel-displays.conf
~/.config/kitty/peel-theme.conf
~/.config/fuzzel/peel-theme.ini
~/.config/strata/themes/peel.toml
~/.config/yazi/theme.toml
~/.config/nvim/colors/peel.lua
~/.config/nvim/plugin/peel-theme.lua
~/.config/zed/themes/peel.json
~/.config/starship.toml
~/.config/copyq/themes/peel.ini
~/.config/Kvantum/Peel/
~/.config/Kvantum/kvantum.kvconfig
~/.config/gtklock/config.ini
~/.config/gtklock/style.css
~/.config/systemd/user/peel-lock.service
~/.config/systemd/user/peel-bar.service
~/.config/systemd/user/peel-notify.service
~/.config/systemd/user/peel-notify-ui.service
~/.config/peel-dock/config.json
~/.config/peel-dock/theme.css
~/.config/peel-launcher/config.json
~/.config/peel-launcher/style.css
~/.config/peel/config.toml
~/.config/systemd/user/peel-dock.service
~/.local/share/peel-settings/wallpaper/lock.jpg
~/.local/share/peel-settings/system/sddm/
~/.local/share/peel-settings/system/limine/
~/.floorp/<profile>/chrome/peel-theme.css
~/.floorp/<profile>/chrome/peel-pages.css
~/.floorp/<profile>/extensions/peel-page-theme@peel.local.xpi
~/.local/share/themes/Peel-Dark/
~/.local/share/applications/peel-settings-page-*.desktop
~/.config/gtk-4.0/peel-gtk.css
```

Everything else stays hand-written. The generator never rewrites a config you
own; the first time it runs it adds one marker-tagged include/source/theme
block (inserted after leading comments/`@charset` when required, or before the
first existing `source=` line for Mango display rules so they take precedence),
and after that it only touches its own generated files. Floorp's
`~/.floorp/<profile>/extensions.json` is the one browser-managed file Peel
updates, and only while Floorp is closed, to register its local page-theme
extension; `prefs.js` and `user.js` are never modified. Do not edit those
generated files by hand — use the app or edit `settings.json`. Neovim needs
no edit to `init.lua`: its generated `plugin/peel-theme.lua` is auto-sourced
after startup and applies `colors/peel.lua`.

## Run

```sh
peel settings          # open the GTK app (alias: peel ui)
peel settings --page packages --subtab manage  # deep-link to a Settings page
peel-settings          # same app via the launcher/desktop entry point
peel generate          # regenerate all fragments from settings.json
peel wallpaper         # recolour from the current Variety wallpaper
peel doctor            # read-only health checks; exits non-zero on errors
peel doctor --json     # machine-readable report
peel doctor --category services
peel doctor --fix-safe # apply allowlisted safe fixes, then recheck
peel bootstrap --dry-run # preview restoring a fresh Arch/Fedora/Debian machine
peel bootstrap         # install packages, dotfiles, Peel, services and shell setup
```

It also appears in the application menu as **Peel Settings**.
`eww-settings` remains available as a transitional alias.

Each Settings page also gets a generated searchable desktop entry
(`~/.local/share/applications/peel-settings-page-<page>.desktop`) with
keywords for its subtabs and related terms. Searching for `packages` (or
`lock screen`, `screenshot`, `wallpaper`, …) in the launcher surfaces the
matching page and opens Settings directly on it via
`peel-settings --page <page> [--subtab <subtab>]`. The native launcher treats
these entries as search-only, so they do not clutter the empty-query app list;
fuzzel indexes the same desktop entries. The **Launcher** page has a
**Search Peel Settings pages** switch (`launcher.settings_search`, enabled by
default) that disables the entries and removes the generated files on Apply.

`peel` is the CLI interface for this project. It also exposes the desktop
command modules using the configuration generated from the **Tools** page:

```sh
peel screenshot region
peel notify "Title" "Body"
peel record --quick
peel bin myscript
peel desktop "My App"
peel launch            # active launcher backend (Peel native or fuzzel)
printf 'Open\nCopy\nQuit\n' | peel launch --dmenu --prompt=""
peel launch --list-executables-in-path --placeholder run -I
```

Install or refresh the CLI from this checkout:

```sh
pipx install --editable ~/.config/peel-settings --force
# or run the installer, which also links the completion and app icon:
~/.config/peel-settings/install.sh
```

The GTK app runs with the system Python (which provides GTK 4/libadwaita),
while `peel` runs from its pipx environment. `peel settings`, `peel generate`
and `peel wallpaper` route to the project's entry points so both stay wired
to the same checkout. `peel doctor` runs its read-only checks from the pipx
environment too and delegates GTK-dependent validation to the system Python.

## Restore a new system (`peel bootstrap`)

`peel bootstrap` rebuilds a machine from the same sources this project already
uses: the chezmoi dotfiles repository, its package manifests, `settings.json`
and Peel's generator. It supports the **Arch**, **Fedora** and **Debian**
families (detected from `/etc/os-release`, or overridden with `--distro`).

On a fresh **Arch** machine, clone the dotfiles and run the guided installer
script from the checkout. It checks the machine, asks for `sudo` once, offers
a hidden prompt for the chezmoi age key, shows a dry-run/install menu, and then
runs `peel bootstrap --distro arch` for you:

```sh
git clone https://github.com/AhmedHalim96/dotfiles.git ~/.local/share/chezmoi
~/.local/share/chezmoi/private_dot_config/peel-settings/executable_bootstrap-arch.sh
```

The script also accepts `--dry-run`, `--yes` and any `peel bootstrap` flag
(for example `--skip-packages` or `--skip-foreign`). After the dotfiles are
applied it is available at `~/.config/peel-settings/bootstrap-arch.sh`.

Without the script, on any supported distro, clone the dotfiles and run the
stdlib-only bootstrap module directly from the checkout inside them:

```sh
git clone https://github.com/AhmedHalim96/dotfiles.git ~/.local/share/chezmoi
PYTHONPATH=~/.local/share/chezmoi/private_dot_config/peel-settings \
  python3 -m peel bootstrap --dry-run
# Re-run without --dry-run (and add --yes for an unattended run) when ready:
PYTHONPATH=~/.local/share/chezmoi/private_dot_config/peel-settings \
  python3 -m peel bootstrap
```

Once Peel is installed, use `peel bootstrap --dry-run` / `peel bootstrap`.
Always run it as your normal user; `sudo` is used only for package and system
steps. It is safe to re-run.

Before the encrypted dotfiles can be applied, restore the chezmoi age identity
to `~/.config/chezmoi/key.txt` (mode `600`) from the Bitwarden secure note
`chezmoi age key`. Bootstrap checks the key and fixes its permissions; it stops
with instructions before applying if encrypted files exist without the key.

Stages performed:

1. **Base tools** — installs missing `git`, `age` and `chezmoi` with the
   distro's package manager.
2. **Dotfiles checkout** — reuses `~/.local/share/chezmoi` when it already
   looks like the dotfiles repository, otherwise clones `--dotfiles-url`.
3. **Packages** — installs Peel's built-in core set plus the dotfiles package
   lists. On Arch it uses `.repo/packages/native.txt` with `pacman`, builds
   `yay-bin` from the AUR if needed, and installs `foreign.txt` with `yay`
   (including `eww` and `sddm-astronaut-theme`). On Fedora/Debian it maps the
   Arch manifests through `peel/bootstrap/data/arch.json`,
   `fedora.json` and `debian.json` to `dnf`/`apt` names, preferring
   `.repo/packages/fedora.txt` or `debian.txt` if the
   dotfiles later add them. Unavailable apt packages are skipped, and Arch
   packages with no mapping are written to
   `~/.local/state/peel-bootstrap/unmapped-<family>.txt`; packages that need a
   manual/source build (`eww`, `mangowm`, `matugen`, `gtklock`, `limine`,
   `sddm-astronaut-theme`) are listed separately.
4. **Apply dotfiles** — writes `~/.config/chezmoi/chezmoi.json` only when no
   chezmoi config exists (deriving the age recipient from the identity), then
   runs `chezmoi apply --keep-going --exclude=scripts`. Arch-only dotfiles
   scripts are deliberately not executed on other distros.
5. **Portable post-apply steps** — runs the distro-agnostic dotfiles scripts
   (Python tools, `~/.local/bin` symlinks, MIME defaults) and refreshes
   `fc-cache`; if the Peel install is skipped, the Python-tools script is
   skipped with a note because it also installs non-Peel tools.
6. **Peel CLI** — `pipx install --editable` from the applied checkout and links
   the Zsh completion.
7. **Generate outputs** — runs `gen_config.py --skip-hooks --no-system-commit`
   from the live checkout with the system Python.
8. **Root helper** — runs `system/install-root-helper.sh` with `sudo` for the
   fixed-scope SDDM/Limine/systemd integration (warns if `sddm-astronaut-theme`
   is missing).
9. **User services** — reloads systemd user units and enables the units that
   exist. The bar unit follows `settings.json`: `peel-bar.service` when
   `bar.runtime` is `gtk` or `eww-bar.service` for the legacy eww runtime.
   Notification service ownership follows `notifications.backend`:
   `peel-notify.service` for the native Peel daemon (default) or
   `swaync.service` when SwayNC is selected. For SwayNC, bootstrap unmasks the
   unit if needed and disables `peel-notify.service` and
   `peel-notify-ui.service` so only one daemon owns
   `org.freedesktop.Notifications`. In eww mode with the native backend,
   bootstrap enables `peel-notify-ui.service` (the standalone notification
   overlay); with the GTK bar or SwayNC it disables that unit.
10. **Login shell** — changes the login shell to `zsh` with `chsh` when needed.

Useful flags: `--distro auto|arch|fedora|debian`, `--dry-run`, `-y`/`--yes`,
`--dotfiles-url`, `--dotfiles-dir`, `--age-key`, `--settings`,
`--repo-dir`, `--skip-packages`, `--skip-foreign`, `--core-only`,
`--skip-dotfiles`, `--skip-post-scripts`, `--skip-peel`, `--skip-generate`,
`--skip-root-helper`, `--skip-services` and `--skip-shell`. `--dry-run` prints
every command without changing the machine. Bootstrap never commits, never
rewrites an existing chezmoi config, and does not delete unrelated files.

`peel doctor` package install hints also follow the detected distro family
(`pacman`, `dnf` or `apt`) wherever it suggests installing missing tools.

## Code layout

`gen_config.py` and `peel_settings.py` are thin entry points that keep the
existing commands and imports working. The implementation is split by concern:

- `peel/cli.py` and `peel/modules/` — the unified `peel` CLI (`settings`, `ui`,
  `generate`, `doctor`, `bootstrap`, `wallpaper`, `screenshot`, `notify`,
  `record`, `bin`, `desktop`, `launch`) and its command modules.
  `peel/config.py` loads `~/.config/peel/config.toml` with defaults and a
  legacy `screenshot.toml` fallback.
- `peel/bootstrap/` — the stdlib-only cross-distro bootstrap:
  - `distro.py` — `/etc/os-release` parsing and family detection.
  - `runner.py` — visible or dry-run subprocess wrapper.
  - `package_plan.py` — manifest reading, package-plan resolution, install
    hints and `PACKAGE_DATA` loading; `package_install.py` — pacman/dnf/apt
    and AUR installers.
  - `data/meta.json` plus one editable file per family (`arch.json`,
    `fedora.json`, `debian.json`) for core sets and Arch→Fedora/Debian
    mappings.
  - `models.py` — `BootstrapOptions`, `BootstrapReport`, `BootstrapAbort`.
  - `context.py` — shared run state, output helpers and preparation/preview.
  - `stages/` — one module per area: `packages.py` (base tools, package
    install), `dotfiles.py` (clone, age key, chezmoi apply, post-apply
    scripts), `peel.py` (pipx install, generation) and `system.py` (root
    helper, user units, login shell).
  - `engine.py` — stage ordering and summary; `core.py` — thin compatibility
    facade re-exporting the public bootstrap API.
- `completions/_peel` — Zsh completion for every `peel` subcommand and option.
- `setup.py`, `install.sh` and `bootstrap-arch.sh` — editable pipx
  packaging, local CLI/icon installer and guided fresh-Arch setup wrapper.
- `peelgen/modules.py` — the shared bar-module catalog, default per-monitor
  layouts and layout validation helpers.
- `peelgen/schema/` — defaults (`defaults.py`), target directories and Floorp
  resolution (`targets.py`) and the settings sanitizer (`sanitize.py`).
- `peelgen/settings_pages.py` — shared Settings page catalog (titles, icons,
  categories, subtab names and search keywords) used by the window sidebar,
  `peel-settings --page` validation and generated launcher entries.
- `peelgen/generators/` — one module per generated target (`eww`, `mango`,
  `kitty`, `fuzzel`, `strata`, `yazi`, `neovim`, `zed`, `starship`, `floorp`,
  `copyq`,
  `swaync`, `gtklock`, `gtk`, `sddm`, `limine`, `dock`, `launcher`, `commands`,
  `settings_search`, `bar_gtk`, `notify`), plus `floorp_ext` for packaging and registering the local
  page-theme extension. `bar_gtk/` is a package split into `config.py`,
  `style.py`, `popup/` sections and `service.py`; `notify.py` generates the
  `peel-notify.service` and `peel-notify-ui.service` units.
- `peelgen/dock_entries.py` — freedesktop `.desktop` entry parser shared by the
  dock daemon and for resolving installed applications and their icons.
- `peelgen/notifications.py` — stdlib notification history store (title/body,
  icons/images, actions, timeouts, replacement, DND, paused expiry deadlines,
  history cap and image cleanup), status snapshots and grouping/time helpers
  shared by the daemon, bar and tests.
- `peel_launcher.py`, `peel_launcher_service.py` and `peellauncher/` — native
  GTK4 + gtk-layer-shell launcher and its warm persistent service
  (`apps.py` for XDG desktop-entry indexing, PATH executable discovery, fuzzy
  ranking and launching; `options.py` for fuzzel-compatible CLI/config
  parsing; `dmenu.py` for dmenu input/column handling; `frecency.py` for
  launch history; `layout.py` for placement/per-monitor overrides; `icons.py`
  for the custom icon resolver/cache; `protocol.py`, `client.py` and
  `service.py` for the stdlib-only Unix-socket transport; `ui.py` for the
  reusable layer-shell window).
  `peel/modules/launch_mod.py` implements the `peel launch` backend switch:
  `launcher.backend` selects `peel` (native) or `fuzzel`, forwarding every
  argument unchanged and preserving stdin/stdout. The switch is read at
  invocation time and defaults to fuzzel until the native backend is selected.
  Mango keybindings and helper scripts (`run-cmd`, `zopen`, `conf-editor`,
  `client-actions.sh`, `screenshot`, `fuzzel-pass`, and the file watcher)
  invoke `peel launch` instead of `fuzzel` directly, so changing
  `launcher.backend` in Settings applies to every launcher entry point on the
  next invocation without editing keybindings or scripts. For the native
  backend, the generated `peel-launcher.service` keeps the Python/GTK process,
  hidden layer-shell window, desktop/PATH index, stylesheet and icon cache
  warm; `peel launch` hands requests to it over
  `$XDG_RUNTIME_DIR/peel/launcher.sock` and transparently falls back to the
  one-shot launcher if the service is stopped, stale or fails. App-mode
  stdin is never read and dmenu input is only requested after the handshake,
  with captured stdin replayed on fallback.
  The native launcher implements the commonly used fuzzel interface:
  `--dmenu`/`--dmenu0`, `--index`, `--only-match`, `-R/--no-run-if-empty`,
  `--with-nth`/`--accept-nth`/`--match-nth`/`--nth-delimiter`, prompt,
  placeholder, lines, width, icons, `--password` hidden input,
  selection/search/auto-select, anchor and margins, output monitor,
  font/icon theme, `-F/--fields`
  (`filename,name,generic,exec,categories,keywords,comment`),
  `--show-actions` desktop action entries, launch prefix/terminal, config,
  override and check-config options, plus `--list-executables-in-path` with
  typed command arguments. History is stored in
  `~/.local/state/peel-launcher/history.json`; the Launcher settings page has a
  **Clear history** button.
- `peel-dock/peel_dock.py` — executable entry point for the GTK3 +
  gtk-layer-shell dock daemon. The implementation lives in the
  `peel-dock/peeldock/` package (`config`, `loaders`, `mango`, `render`,
  `windows`, `panel`, `animation`, `pointer`, `previews`, `context_menu`,
  `actions`, `lifecycle` and `app`). It reads
  `~/.config/peel-dock/config.json` and `theme.css`, tracks Mango clients and
  monitors with `mmsg`, renders hover magnification, and reloads live on
  `SIGHUP`.
- `peelgen/floorp-page-theme/` — source of the sideloaded
  `peel-page-theme@peel.local` extension: the vendored MIT-licensed Dark
  Reader API bundle v4.9.135, its licence, the page palette bridge and
  manifest. Peel Settings builds the deterministic XPI from these files.
- `peelgen/assets.py` — Variety wallpaper discovery and the 1920×1080 JPEG
  copies for the lock screen, SDDM and Limine.
- `peelgen/common.py` — shared paths and colour/number helpers.
- `peelgen/outputs.py` — generated paths, backups, hand-written hooks and the
  write pipeline.
- `peelgen/bar_runtime.py` — stdlib-only service lifecycle helpers for the
  experimental GTK bar and the eww/GTK runtime switch.
- `peelbar/` — native GTK4 layer-shell bar: per-monitor surface, generated
  palette, clock, ready marker, status probes (`status/`, split by Wi-Fi,
  Bluetooth, audio, battery, MPRIS, layouts, notifications and the background
  monitor), shared overlay popups (`popups.py`), the ported quick-settings
  panel (`control_center/`, assembled from bar/widgets/panel/actions mixins
  plus `pages/`), native notifications (`notifications/`: D-Bus daemon, client,
  standalone eww overlay and eww bridge, plus toast/drawer/HUD surfaces) and
  transient system HUD watchers (`hud.py`).
- `peelgen/health/` — the GTK-free health-check model shared by `peel doctor`
  and the System page: runtime/config/service/system/environment/font/dotfile
  checks (`checks/`), allowlisted fixes (`fixes/`), result models and a
  patch-compatible package facade.
- `peelgen/cli.py` — the generator command line.
- `peelui/eww.py` — bar process control, revisions, windows and apply lock.
- `peelui/integrations/` — bindings split by domain: Mango/Strata/SwayNC
  reloads and lock bridge (`services`), Neovim (`neovim`), CopyQ (`copyq`),
  GTK application (`gtk`), dock service supervision (`dock`), generated-output
  validation (`validate`, `bar_validation`, `gtk_validation`,
  `kvantum_validation`), with public names re-exported from
  `peelui.integrations`.
- `peelui/lockwatch.py` — the logind `Lock` signal to gtklock bridge.
- `system/` — the one-time root helper installer, the fixed-scope root helper
  and the `peel-system-sync` systemd units.
- `peelui/widgets.py` — reusable colour/number/text/dropdown rows.
- `peelui/droidcam.py` — GTK-free DroidCam helpers for reading the DroidCam
  GUI config, detecting v4l2loopback devices and stream buffers, building
  `droidcam-cli`/ffmpeg/mpv commands and computing camera recording paths.
- `peelui/packages.py` — GTK-free package helpers for pacman/AUR cache sizes,
  orphan discovery, package search, available updates, IgnorePkg pinning,
  paccache/pacman/systemd/`yay` command construction, repo and AUR update
  discovery, the existing `paccache-download` service mode/status,
  update-reminder preferences/units, reusable sudo/pkexec privileged execution
  and safe cache directory cleanup.
- `peel/update_reminder.py` — user-timer entry point that checks `pacman -Qu`
  and sends an update-reminder desktop notification while reminders are
  enabled.
- `peelui/pages/` — one mixin per page (`appearance`, `bar`, `mango`,
  `displays`, `apps`, `commands`, `droidcam`, `dock`, `wallpaper`,
  `notifications`, `system`, `packages`, `launcher`) with its `build_*`,
  `populate_*` and `collect_*` methods.
- `peelui/assets/hicolor/` — the Peel Settings application icon in standard
  freedesktop sizes; `peelui/common.py` exposes it to GTK and `install.sh` /
  `peel bootstrap` install it into the user icon theme.
- `peelui/window.py` — window shell, populate/collect orchestration and the
  apply pipeline.
- `peelui/app.py` — application object, wallpaper sync worker and CLI.
- `tests/` — stdlib `unittest` coverage for the health model, fixes, CLI
  options/JSON/exit codes and the validation subprocess bridge.

## Pages

The app uses a GNOME Settings-style vertical sidebar grouped into sections.
On narrow windows it collapses into a page list with back navigation, while
the Apply and Reset buttons stay in the page header. Pages with several
modules expand their subtab list vertically under the active main tab in the
sidebar (Bar: General/Appearance/Layout; Mango: Layout/Colors/Effects; App
integrations: Terminal/Editors/Desktop/Browser; Tools:
Screenshot/Recording/Tools; Dock: Behaviour/Appearance/Items;
Wallpaper: Wallpaper/Extraction; System:
Status/Lock screen/Login screen/Boot menu), and remember the last subtab when
you return to a main tab. The Notifications page selects the notification
backend and shows only the controls for the selected backend: Peel
notification defaults for the native backend, or SwayNC geometry and theme
settings for SwayNC.

Sidebar sections:
- **Appearance** — Wallpaper, Palette & theme, GTK & Qt, App integrations.
- **Desktop** — Bar, Dock, Launcher, Notifications, Mango, Displays.
- **Apps & Tools** — DroidCam, Tools.
- **System** — System health, lock screen, login screen and boot menu, plus
  Hardware for read-only hardware health checks and periodic reports, and
  Packages for maintenance, package search/install/pin/uninstall,
  auto-update management and update reminders.

- **Palette & theme** — presets applied to every app, base surface/border
  colors and accent colors for icons and status badges.
- **GTK & Qt** — GTK theme generation/picker, icon theme, font and dark-mode
  preference, and the Kvantum Peel Qt theme switch.
- **Bar** — bar geometry (height, margins,
  padding, opacity, radius scale, font scale, border), and a per-monitor
  ordered layout editor with Left, Centre and Right columns. Modules can be
  dragged between or within columns, added from the catalogue, removed, copied
  to all monitors or reset independently. The system tray is always pinned at
  the far right and is not draggable. The Bar page also selects the bar
  runtime (eww or GTK); in the GTK bar the control-center cluster includes the
  notification bell with an unread badge (left click opens the drawer, right
  click toggles Do Not Disturb).
- **Mango** — border width/radius, inner and outer gaps, focused/unfocused
  opacity, blur and shadows, plus every window color (focus, urgent, drop,
  split, maximized, scratchpad, global, overlay, root, shadow).
- **Displays** — detects connected outputs with `wlr-randr` and edits Mango
  `monitor_rule` entries: enable/disable, resolution and refresh rate, scale,
  X/Y arrangement, rotation/flip (all eight transforms), VRR/adaptive sync and
  the XWayland primary output. The Arrangement canvas draws each output
  proportionally to its logical size (resolution, scale and rotation) and
  supports drag-and-drop with edge/centre snapping. Clicking a display (or
  picking it from the Display dropdown) shows only that monitor's settings
  below the canvas. Layouts can be dragged past the origin and are normalised
  back to non-negative coordinates for XWayland on release; dragging persists
  the connected outputs' arrangement.
  Apply writes `peel-displays.conf` and reloads Mango. Saved rules for
  currently disconnected outputs are kept, and Clear removes generated
  overrides so the hand-written `monitors.conf` takes over again. Changing a
  single output control without dragging only writes that output, so
  untouched live displays keep using the hand-written monitor rules.
- **DroidCam** — starts the headless, video-only `droidcam-cli` client for a
  phone on Wi-Fi/LAN or USB (ADB) and writes its stream into a detected
  v4l2loopback camera. **Start DroidCam** launches the client in the background;
  **Listen until connected** retries the client and waits for the loopback
  stream to become active. Blank Wi-Fi IP/video-size values fall back to the
  read-only `~/.config/droidcam` defaults, and the loopback device dropdown
  lists detected virtual cameras (Auto prefers `/dev/video0`). Once the camera
  is connected, **View**, **Record** and **View & Record** start an mpv/ffplay
  preview, an ffmpeg MP4 recording in the chosen folder, or both at once.
  **Stop feed** finalizes the recording while leaving the client running;
  **Stop DroidCam** stops the client, listener and feed. The **View camera feed
  automatically** and **Record camera feed automatically** switches control
  what the listener starts on connect and are saved with Apply. Connection and
  feed status rows show the live device, listener wait/errors and elapsed
  recording time, and closing the window stops all managed processes and saves
  an active recording.
- **Notifications** — selects the notification backend: **Peel (native)**
  (`"notifications": {"backend": "gtk"}`, native `peel-notify.service`) or
  **SwayNC** (`"notifications": {"backend": "swaync"}`, `swaync.service`).
  Apply switches the running unit, stops and disables the other daemon, and
  reports a failure if the target cannot start (restoring the previous
  backend). Native notifications render in both bar runtimes: the GTK bar
  embeds the overlay, while eww runs `peel-notify-ui.service`. The eww
  control center reads the active backend and routes its status and actions
  through `peelbar/notifications/bridge.py`. With **Peel (native)** selected,
  the page shows the `peel notify` defaults (duplicate suppression window,
  default urgency, app name and icon) and a test-notification button. With
  **SwayNC** selected, it shows SwayNC position, panel and notification size,
  timeout, opacity, corner radius and the Peel theme switch. Only the selected
  backend's settings are visible.
- **App integrations** — kitty background opacity, font family and size; the
  Starship prompt switch; the Yazi theme switch; the Neovim/LazyVim
  colorscheme switch with transparent-background control; the Zed theme
  switch; the CopyQ theme switch with its accent choice; the Strata Peel theme
  switch; and the Floorp chrome and page palette switches with their accent
  choice and ignored-sites list.
- **System** — health checks with allowlisted fixes, plus the gtklock lock
  screen switch and logind bridge, the SDDM Astronaut login theme, and the
  Limine boot menu palette/wallpaper switches.
- **Packages** — split into three nested tabs:
  - **Maintenance** — read-only status for the pacman cache, orphaned
    packages, available updates, pinned packages and yay/paru caches with
    **Recheck**. **Clean old cached versions** runs `paccache -r -k N` while
    retaining 1, 2 or 3 newest versions per package; **Remove uninstalled
    packages** runs `paccache -r -u -k 0`; **Remove…** on the orphan expander
    runs `pacman -Rns --noconfirm` for the listed dependencies; and **Clear…**
    empties existing `~/.cache/yay` or `~/.cache/paru` directories.
  - **Manage packages** — a Synaptic-like table of the full package catalog
    (official repositories from `pacman -Ss` plus installed foreign/local
    packages from `pacman -Qm`) with columns for package, installed and
    available versions, repository, status and description. Typing in the
    search field also queries the installed AUR helper (`yay -Ss --aur` or
    `paru`) and adds matching AUR packages with the `aur` repository. The
    search field filters by name, repository or description, and the status
    dropdown filters by **All packages**, **Installed**, **Not installed**,
    **Pinned**, **Updates available** or **Foreign / AUR / local**. Click
    column headers to sort, and multi-select rows in the table. Right-click the
    selection (or use the **Actions** menu) to **Install selected**:
    repository packages use `pacman -S --needed --noconfirm`, AUR packages use
    `<helper> -S --aur --needed --noconfirm`, and mixed selections install the
    repository batch first and then the AUR batch. **Uninstall selected** uses
    `pacman -Rns --noconfirm` (or `IgnorePkg` updates for pinning), and works
    for installed AUR/foreign packages too. **Pin selected** or **Unpin
    selected** add/remove packages in `IgnorePkg` in `/etc/pacman.conf` so
    upgrades skip their installed version. The footer shows the selected
    package details or a summary of the selection.
  - **Updates** — manages the system's existing `paccache-download.service`
    and `paccache-download.timer` instead of creating a duplicate timer. It
    reports the current mode, timer state, last and next run; can enable or
    disable the timer; can run the service immediately; switches between
    download-only (`pacman -Syuw --noconfirm`, the existing service command)
    and download-and-install (`pacman -Syu --noconfirm`, via a Peel drop-in at
    `/etc/systemd/system/paccache-download.service.d/peel-auto-update.conf`);
    and lists pending repository updates from `pacman -Qu` with **Install…**
    running `pacman -Su --noconfirm`. **AUR updates** lists pending updates
    for installed AUR packages from the first available helper (`yay -Qua` or
    `paru -Qua`) with **Update…** running `<helper> -Sua --noconfirm
    --sudoloop --sudoflags=-A` through the askpass provider (Peel Launcher
    first, then zenity/yad); those
    updates also appear in the **Manage packages** updates filter. **Update
    reminders** can be enabled with an
    interval (6h/12h/24h/3 days) using `~/.config/peel/packages.json` and a
    Peel user timer (`peel-update-reminder.timer`) that sends a desktop
    notification when updates are pending; **Notify now** sends a reminder
    immediately.
  Root package operations show a confirmation dialog first, then refresh the
  status and report the result in a toast. When `sudo` and an askpass provider
  (`peel`, `zenity`, or `yad`) are available, the first privileged action — or
  the **Authenticate** button on the **Administrator session** row — prompts once
  through `peel launch --dmenu --prompt-only --password` and establishes
  sudo's temporary credential cache. If `peel` is unavailable, Peel Settings
  falls back to a `zenity` or `yad` password prompt. Later privileged actions
  reuse that cached sudo timestamp instead of prompting again until sudo's
  timeout expires. If sudo or askpass is unavailable, Peel Settings falls back
  to `pkexec` for polkit authentication.
  AUR installs and updates run the configured AUR helper as your desktop user
  (never as root) with `--sudoflags=-A` and `SUDO_ASKPASS` pointing at the
  same password prompt. A small shell wrapper authenticates with `sudo -A -v`
  and then `exec`s the helper without changing its process ID, so the helper's
  internal sudo calls reuse that cached timestamp and `--sudoloop` keeps it
  alive during long builds. When sudo's timestamp cache is shared (same
  terminal or `timestamp_type=global`), an existing **Administrator session**
  cache is reused without another prompt; with parent-process timestamps the
  AUR run asks once through Peel Launcher and reuses that timestamp for the
  whole build.
  Long-running actions (installing/uninstalling packages, updating, running
  the scheduled update service, cache/orphan cleanup, pinning and reminder
  tests) also open a progress dialog with a spinner, elapsed time and live
  command output; when the action finishes the dialog shows the final result
  and a **Close** button. Packages actions run immediately and do not modify
  `settings.json`, so Apply/Reset stay hidden on this page.
- **Launcher** — the backend switch (**Peel native** or **fuzzel**) and the
  **Search Peel Settings pages** toggle, showing only the settings of the
  selected backend. With **Peel native** selected, it shows the native styling
  and placement controls: width, visible lines, font, icon theme, icon size
  and position (left, right or hidden), border width and corner radius,
  opacity, anchor (top/center/bottom and left/center/right variants),
  horizontal and vertical margins (for example the distance from the top
  edge), and per-monitor overrides keyed by monitor connector so each display
  can keep its own anchor and offsets. With **fuzzel** selected, it shows
  fuzzel font, icon theme, width, lines, border width and corner radius. Both
  backends read the switch and generated `config.json` when `peel launch`
  runs, so changes take effect on the next invocation without restarting
  anything. Mango keybindings and the
  helper scripts call `peel launch`, so they follow the same backend switch
  automatically. CLI `-a`, `--x-margin` and
  `--y-margin` still override the configured placement for a single launch.
- **Tools** — settings for the `peel` CLI command modules, written to
  `~/.config/peel/config.toml`: screenshot capture behaviour, save folder,
  format and external command templates; recording save folder, container,
  codec, pixel format, preset, CRF, FPS, audio and audio source; script
  install folder, editor and shebang; desktop entry applications folder,
  editor, categories and terminal preference. The `peel notify` defaults
  (dedupe window, urgency, app name and icon) live on the **Notifications**
  page with the native notification backend. Recording defaults to
  `libx264` at CRF 22 for much smaller, widely compatible files;
  `libx264rgb` remains available when maximum color fidelity matters more
  than file size, and `yuv444p` keeps text sharper than `yuv420p` at a
  moderate size cost. FPS `0` keeps wf-recorder's update-driven recording;
  a positive value records at a constant frame rate. Each group also has GUI actions that run with the
  values currently shown in the page and report results in a toast: **Capture**
  opens the screenshot modes, **New script** opens a script form (name and
  contents, installed executable), and **New entry** opens a desktop-entry
  form (name, command, comment, categories, keywords and terminal preference).
  The **Notify** test button lives on the **Notifications** page. The CLI still uses the
  configured editor for `peel bin` and `peel desktop`. **Region** and
  **Monitor** start `wf-recorder` directly without opening a terminal;
  **Monitor** opens a monitor picker so you choose which output to record
  (the focused output is marked, and the CLI prompts when multiple outputs are
  connected). The
  **Recording status** row shows selection/starting, elapsed recording time,
  the output path, paused/stopping state and the last saved or failed result.
  **Pause** / **Resume** suspends and resumes `wf-recorder` with
  `SIGSTOP`/`SIGCONT`, **Stop** sends `SIGINT` so the file is finalized, and
  closing the window while recording also stops and saves it. The `peel`
  modules read the generated file on their next run; no running service needs
  reloading.
- **Dock** — enable/start or disable/stop the Peel dock service, choose
  placement (`Auto` follows the focused monitor, `All monitors` shows a dock
  on every connected screen, or pin it to one output), auto-hide, hover reveal
  delay, hide delay, bottom reveal-strip height, icon size, panel opacity,
  hover magnification and
  maximum scale, running indicators, grouped unpinned windows, macOS-style
  hover window previews, and the ordered dock item list. Items can be added
  from installed desktop applications, separators, or custom shell commands
  with a name and icon; items can be reordered or removed. Pinned items stay
  in their configured positions and list all of their windows in the hover
  preview strip.
- **Wallpaper** — the current Variety wallpaper with a preview, a one-click
  *Use wallpaper colors* action, matugen scheme/mode/source-color pickers and
  the automatic-sync switch.
- **System** — a read-only health dashboard with a status banner, **Recheck**
  button and expandable rows grouped by category (Runtime, Config/outputs,
  User services, System integration, Environment, Fonts and Dotfiles).
  Checks run on a background thread and render on the GTK main loop. Allowlisted
  safe fixes run from their row (with confirmation for regenerate fixes) and
  re-run checks; root/manual actions expose a **Copy command** button instead of
  executing. The page does not edit settings, so Apply and Reset are hidden
  while it is visible.
- **Hardware** — read-only hardware health checks with a status banner,
  **Recheck** button and expandable rows for temperatures (hwmon/thermal
  sensors), storage SMART health (via `smartctl`), battery health and cycle
  count, fans and memory/swap. Startup, **Recheck** and report runs never
  prompt for a password; they use cached sudo credentials silently when
  available. The **Authenticate** button beside **Storage SMART health**
  prompts through the same Peel Launcher askpass prompt and temporary sudo
  credential cache as package actions, then rechecks with privileged
  `smartctl`; missing tools, permissions and unsupported devices report clear
  `unknown`/limited-visibility statuses instead of failing. **Periodic health
  check reports** can be enabled on a timer (every
  6, 12, 24, 72 hours or 7 days), optionally notify when warnings or errors
  are found, and save timestamped text/JSON reports under
  `~/.local/state/peel/hardware-reports` with `latest.txt` and `latest.json`
  copies. **Run report now**, **View** and **Copy path** act on the saved
  report immediately. Preferences live in `~/.config/peel/hardware.json` and
  user units in `~/.config/systemd/user/peel-hardware-report.{service,timer}`;
  like Packages, this page does not edit `settings.json`, so Apply and Reset
  are hidden while it is visible.

One **Apply** button at the top of the window applies every dirty page at once
and reports exactly which targets were updated.

## Health checks (System page and `peel doctor`)

`peelgen/health/` is the shared, GTK-free implementation behind both the
System page and `peel doctor`. Checks are read-only by default, tolerate missing
tools and report `ok`, `warn`, `error` or `unknown`. Categories are `runtime`,
`config`, `services`, `system`, `environment`, `fonts` and `dotfiles`.

`peel doctor` supports `--json`, `--category`, `--fix-safe`, `--fix-id`,
`--sync-chezmoi-from` and `--sync-chezmoi-to`, and exits non-zero when errors
remain or a fix fails. `--fix-safe` only runs fixes marked `safe` in the
selected category (or all categories), then re-runs the checks.
`--sync-chezmoi-from` and `--sync-chezmoi-to` are shortcuts for
`--fix-id fix_chezmoi_from_repo` and `--fix-id fix_chezmoi_to_repo`; the two
directions are always explicit so local modifications are never silently
overwritten. The current fix registry is:

- `fix_create_dirs` (`safe`) — create missing Peel config/runtime directories.
- `fix_services` (`safe`) — reload user units, enable and start expected
  services such as the active bar unit (`peel-bar.service` or
  `eww-bar.service`), `peel-notify.service`, `peel-notify-ui.service`
  (eww runtime with the native notification backend), `peel-dock.service`,
  `peel-lock.service` and `peel-wallpaper.path`. It also stops/disables the
  unselected notification daemon and any standalone overlay that is not needed
  for the active runtime/backend.
- `fix_age_key_perms` (`safe`) — restrict `~/.config/chezmoi/key.txt` to mode
  `600`.
- `fix_regenerate` (`needs_apply`) — run the generator to refresh mismatched or
  missing outputs and stage the system manifest; in the GUI this asks for
  confirmation.
- `fix_chezmoi_from_repo` (`needs_apply`) — run `chezmoi update --force` to
  pull the dotfiles repository and apply its tracked state to the home
  directory. Local pending diffs in managed files are overwritten, so capture
  local edits to the repo first if needed.
- `fix_chezmoi_to_repo` (`needs_apply`) — run `~/.local/bin/chezmoi-sync` to
  capture local changes (re-add tracked files, add new files, refresh package
  lists), commit them and push to the dotfiles repository. Local modifications
  are preserved; this never applies changes from the repo.

In the System page, the Chezmoi status row offers both **Sync to repo** and
**Sync from repo** buttons, each confirmed with a dialog before running. Root-
required or manual actions (installing packages, the root sync helper,
restoring a missing age key, repairing permissions during system sync, etc.)
only print or copy a command. Dotfiles checks report the chezmoi source tree,
`chezmoi status` differences and age-key permissions.

## Hardware health and periodic reports

`peelgen/hardware.py` is a separate GTK-free read-only probe module behind the
Hardware page and the `peel.hardware_report` user-timer entry point. It checks:

- temperatures from `/sys/class/hwmon` (falling back to
  `/sys/class/thermal`), warning at 85°C and erroring at 100°C;
- storage SMART health for physical block devices using `smartctl -H -j`
  JSON, including NVMe wear/media errors and ATA reallocated/pending/
  uncorrectable sectors; the Hardware page's **Authenticate** button prompts
  for sudo via the shared Peel Launcher askpass prompt and reuses the temporary
  sudo cache (running `sudo -n -- smartctl`), while startup checks, rechecks,
  manual reports and periodic reports never prompt and only use an already
  cached sudo timestamp; permission failures suggest
  `sudo smartctl -H /dev/<disk>`;
- battery health from energy/charge full vs. design values plus cycle count
  and status;
- fan RPM sensors from hwmon; and
- memory and swap usage from `/proc/meminfo`.

`python3 -m peel.hardware_report` reads `~/.config/peel/hardware.json`
(`periodic_report`, `report_interval_hours`, `notify_on_issues`), runs the
checks, saves reports and notifies via `notify-send` only for warnings/errors
when enabled. It reuses cached sudo credentials non-interactively for
`smartctl` when available. `--force` runs even when periodic reporting is
disabled, `--dry-run` prints without saving, and `--json` prints the JSON
payload.
Reports keep the latest 30 timestamped pairs under
`~/.local/state/peel/hardware-reports` (mode `0644`) and atomically refresh
`latest.txt`/`latest.json`. The Hardware page's timer controls write user units
`peel-hardware-report.service` and `peel-hardware-report.timer` and run
`systemctl --user daemon-reload`, `enable --now` and `restart`; disabling
stops the timer and removes the generated units.

## How applying works

- **Notifications** — selecting a different notification backend updates
  `settings.json`, regenerates outputs, then transfers ownership of
  `org.freedesktop.Notifications`: the old daemon is stopped and disabled and
  the selected daemon is unmasked/enabled/started. The standalone overlay
  (`peel-notify-ui.service`) is started/stopped to match `bar.runtime` and the
  backend. A failure restores the old settings, generated files, daemon and
  overlay state.
- **Bar** — color, appearance, layout and wallpaper changes are regenerated
  and applied to the active runtime. In the eww runtime they are compile-checked
  in an isolated eww instance and applied by restarting `eww-bar.service`; every
  monitor's generated layout and window are validated, all configured windows
  are reopened, and the loaded revision is verified before the apply succeeds.
  With `bar.runtime` set to `gtk`, `~/.config/peel-bar/config.json` and
  `style.css` are rewritten, `peel-bar.service` is restarted and its ready
  marker is verified. When the bar content and runtime did not change and the
  active bar is running, Apply leaves the bar files and service alone. When a
  bar restart is needed, the running bar is stopped before writing generated
  fragments so eww never hot-reloads them in place.
- **Tools** — `~/.config/peel/config.toml` is regenerated from the shared
  `settings.json` and validated as TOML before anything is applied. The
  `peel` CLI modules (`screenshot`, `notify`, `record`, `bin`, `desktop`)
  load their section from it at invocation time. The legacy
  `~/.config/peel/screenshot.toml` is still used as a fallback until the
  generated config exists, and is never modified by Peel Settings.
- **DroidCam** — connection fields, recording folder and automatic listener
  switches are stored under `settings.json` `droidcam`; Apply only saves them
  (no generated files or services are rewritten). The Start/View/Record buttons
  use the values currently shown on the page and manage their own background
  processes. Preview uses `mpv` (or `ffplay` fallback), recording uses
  `ffmpeg` `libx264`/`yuv420p` into `droidcam-<timestamp>.mp4`, and View &
  Record pipes the same ffmpeg encode to the preview while writing the MP4.
  Stop sends `SIGINT` so the MP4 is finalized; closing the window also stops
  and saves it.
- **Dock** — `config.json`, the palette-driven `theme.css` and
  `peel-dock.service` are generated, then Apply either enables/starts (or
  reloads with `SIGHUP` when already running) the dock service, or disables and
  stops it. A palette-only change reloads a running dock without starting a
  stopped one. The dock keeps its hidden layer unmapped and maps only a thin
  transparent bottom trigger, so it reserves no screen space and passes clicks
  through everywhere else. Clicking an application with open windows focuses
  its most recent window (restoring it if minimized) instead of launching a
  second copy; otherwise the desktop entry is launched in its own transient
  systemd scope so stopping the dock does not stop apps it started.
- **Mango** — `peel.conf` is sourced last from `config.conf`; the app asks
  `mmsg dispatch reload_config` to reload it. Display rules are written to
  `peel-displays.conf`, which the generator sources *before*
  `conf.d/monitors.conf`: Mango applies only the first matching `monitor_rule`
  per output, so generated display edits win over the hand-written monitor
  rules while untouched outputs still fall back to them. An empty
  `settings.json` display list emits no rules and leaves the hand-written
  config in control.
- **Launcher** — `~/.config/peel-launcher/config.json` and `style.css` are
  regenerated with the palette. The backend is read when `peel launch` runs, so
  switching between native Peel and fuzzel takes effect on the next
  invocation; fuzzel remains available as a fallback. The native launcher
  searches XDG desktop entries with fuzzy matching and frecency history (recent
  and frequent apps rank first even with an empty query), then launches
  through desktop-entry semantics; with
  `--list-executables-in-path` it also indexes `PATH` executables and runs typed
  `command arg...` lines, while dmenu prompts use the separate `dmenu_lines`
  default from Launcher settings; the result list renders in lazy batches while scrolling
  so huge `PATH` listings stay responsive. Its fuzzel-compatible dmenu mode reads newline- or
  NUL-separated entries from stdin and prints the selected line, index, or
  `--*-nth` column to stdout; Shift+Enter returns the typed text like fuzzel's
  execute-input binding, and cancellation returns exit code 2. Runtime
  flags (`-p`, `--placeholder`, `-l`, `-w`, `-o`, `-f`, `--icon-theme`,
  `--hide-prompt`, `-I`, `--password`, `-a`, margins, `-F/--fields`,
  `--show-actions`, `--config`/`--override`, `--check-config`, `--help`,
  `--version`) work
  alongside the generated config, and fuzzel-style INI configs (including
  `include=`) can be loaded with `--config`. Placement is stored in
  `config.json` as `anchor`, `x_margin`, `y_margin` and `monitor_positions`
  (keyed by connector such as `eDP-1` or `HDMI-A-1`). Styling and placement
  changes use the same generated files and no daemon needs restarting.
  Settings-page search entries (`peel-settings-page-*.desktop`) are generated
  alongside the launcher config; typing a page or setting keyword such as
  `packages`, `lock screen` or `screenshot` runs `peel-settings --page …`,
  which forwards to an already-running Settings window and switches to that
  page/subtab. Disabling `launcher.settings_search` removes only Peel-generated
  entries and leaves hand-written desktop files and the base Peel Settings
  launcher entry untouched.
- **kitty / fuzzel** — the generated fragment is included last, so it wins over
  the hand-written theme. kitty reloads itself; fuzzel picks it up on next
  launch. kitty's ANSI colours are contrast-checked against the background and
  kept visibly distinct; magenta is synthesised when the palette has no purple
  accent, and bright variants are lightened from the normal colours.
- **Strata** — `themes/peel.toml` is written and selected in `settings.toml`.
  Strata reads its theme at startup, so it is restarted when it is running;
  otherwise the theme applies on next launch.
- **Yazi** — `theme.toml` is regenerated from the shared palette for the
  current Yazi theme layout: hover highlighting comes from `[indicator]`, and
  every generated section (tabs, mode blocks, markers, counts, status, popups,
  completion and help) is emitted with palette colours, so nothing falls back
  to the flavor's fixed colours. Text and accent colours are contrast-checked
  against their backgrounds (≥4.5:1 for text, ≥3:1 for borders and
  separators), and icon glyphs are kept from the selected `sweet` flavor but
  recoloured to readable palette shades, so directories, archives, media, code
  and documents all stay in-theme. Yazi reads the theme when it starts, so open
  file managers keep the old colors until reopened. Your original file is
  saved once as `theme.toml.peel-backup`.
- **Neovim / LazyVim** — `colors/peel.lua` contains a base16 colorscheme built
  from the shared palette, with extra links for LazyVim, Snacks, Noice, Trouble,
  Bufferline, Neo-tree and WhichKey. `plugin/peel-theme.lua` is auto-sourced by
  Neovim after startup and applies it, so `init.lua` is not edited. The loader
  watches the `colors/` directory and reapplies the colorscheme whenever Peel
  rewrites `peel.lua`; running instances that expose a server socket are also
  updated live with `:colorscheme peel`. Otherwise the theme applies on the next
  launch. Disabling the switch removes the loader, so the next launch leaves the
  stock colorscheme in charge.
- **Zed** — `themes/peel.json` is a local Zed theme family generated from the
  shared palette: UI surfaces, borders, text, editor/terminal colors, syntax
  highlights, accents and player colors are derived from the same palette,
  with the ANSI terminal colors shared with kitty. The theme is named
  `Peel Dark` or `Peel Light` to match the background brightness and uses
  Zed's `v0.2.0` theme schema. Zed reads `~/.config/zed/themes/` on launch and
  when the theme selector opens, so pick the Peel theme from Zed's theme
  selector (ctrl-k ctrl-t); hand-written `settings.json` is never modified.
  Disabling the switch removes only a Peel-generated `peel.json`.
- **Starship** — `~/.config/starship.toml` is generated from the shared palette
  with a `[palettes.peel]` table, contrast-checked accent and status colors,
  and the container, directory, git, status, duration, Python and Rust
  modules. Starship reads the file at the next prompt, so open shells pick up
  palette changes without a restart. Disabling the switch removes only a
  Peel-generated `starship.toml`.
- **SwayNC** — when enabled on the Notifications page, a marker-tagged block at
  the end of `style.css` defines the notification colors; width, height,
  position and timeout are merged into `config.json` without touching other
  keys. `swaync-client --reload-css` and `--reload-config` apply it to the
  running daemon when SwayNC is selected.
- **CopyQ** — `themes/peel.ini` holds the item list, editor, tab bar, toolbar,
  menu and notification colours. Selected list rows use a solid blended accent
  tint rather than a translucent layer, which CopyQ can paint as a solid accent
  and hide the text. The running CopyQ loads the theme with `loadTheme()`,
  which also saves the values under `[Theme]` in `copyq.conf`. When CopyQ is not
  running, only the `[Theme]` section of `copyq.conf` is updated so the palette
  is in place at the next launch. Other CopyQ settings, commands and tabs are
  not touched, and `copyq.conf` is backed up once as `copyq.conf.peel-backup`
  before the first Peel theme is loaded.
- **Floorp** — `chrome/peel-theme.css` holds the toolbar, tab, URL bar and menu
  colors. It sets both the legacy theme variables and the design-system tokens
  used by current Firefox/Floorp builds, so the selected tab, hover states and
  panels follow the palette. The vertical-tabs expand-on-hover drawer uses the
  same palette background, text, border, tab hover/selection colors and a soft
  palette shadow instead of Floorp's hardcoded `#202020` fallback. `chrome/userChrome.css` gets one marker-tagged
  `@import` of it; `prefs.js` and `user.js` are not touched. Page theming is a
  dynamic, Dark Reader–style engine rather than blanket static overrides:
  `chrome/peel-pages.css` only defines an active marker and a few palette
  variables inside one `@-moz-document regexp()` block. The local unsigned XPI
  `extensions/peel-page-theme@peel.local.xpi` is built from
  `peelgen/floorp-page-theme/` and embeds the official Dark Reader API bundle
  v4.9.135 (MIT, patched only so `ignoreImageAnalysis` also preserves inline
  background images/gradients). Its content script reads the computed palette
  variables and enables Dark Reader with the live palette background, text,
  selection and scrollbar colors plus `styleSystemControls: true` and
  `fixes.ignoreImageAnalysis: ["*"]`. Dark Reader then dynamically fetches and
  rewrites site styles, watches added DOM nodes, inline styles, SVG
  presentation attributes, shadow DOM and iframes, and maps light surfaces and
  text onto the Peel dark palette while preserving images, media, background
  images and gradients. `chrome/peel-pages.css` is imported once from
  `chrome/userContent.css` with a marker-tagged `@import` inserted after any
  leading comments/`@charset`; domains in the ignored-sites list are excluded
  from its regexp together with their subdomains, so those sites (and any page
  while page theming is disabled) have no palette variables and the wrapper
  does nothing. `userContent.css` is backed up once as
  `userContent.css.peel-backup` before the marker block is added. To activate
  the extension, Peel Settings writes the XPI and registers an active, seen
  sideload entry in the profile's `extensions.json`, clearing
  `addonStartup.json.lz4` so the next Floorp launch loads it; this is only done
  while Floorp's profile lock is free. If Floorp is running, palette CSS is
  still updated for the next launch and Apply reports that the extension is
  deferred until you close Floorp and Apply again; Floorp is never restarted.
  A brand-new profile needs one Floorp launch to create `extensions.json`
  before its first registration. The profile is read from
  `~/.floorp/profiles.ini` on every apply.
- **GTK** — with “Use generated Peel theme” on (the default), Peel writes an
  Adwaita-based **Peel-Dark** theme to `~/.local/share/themes/Peel-Dark/`:
  `gtk-3.0/gtk.css` + `gtk-dark.css` come from GTK3's own dark Adwaita
  resources and `gtk-4.0/gtk.css` + `gtk-dark.css` from GTK4's dark Default
  theme. The source CSS colours are remapped token-by-token onto the Peel
  palette, `@define-color` values are overridden with semantic names, each
  rule is contrast-checked (≥4.5:1, or ≥2.5:1 for disabled/backdrop rules),
  and selected rows, labels and selection-mode widgets keep their foreground
  on the palette's contrasting `on_accent` colour even when Adwaita splits the
  selected background and colour into separate rules (so a light accent never
  leaves light selected text), and referenced PNG/SVG assets are recoloured
  into versioned
  `assets/gtk-3.0/` and `assets/gtk-4.0/` trees so the shared asset names never
  collide. Stylesheet `url()`s are rewritten to those trees. The generated
  tree records a hash of the palette, icon theme, generator code and GTK
  libraries, so an apply that changes neither colours nor GTK settings reuses
  the existing theme instead of recolouring all 113 assets again. Because
  libadwaita apps ignore `gtk-theme-name`, the full set of libadwaita named
  colours is also generated into `~/.config/gtk-4.0/peel-gtk.css`. The tracked
  hand-written `gtk-4.0/gtk.css` and `gtk-dark.css` only import that file, while
  `gtk-3.0/gtk.css` keeps only the VTE padding tweak. Turning the switch off
  removes the generated theme tree, empties the libadwaita override (leaving
  the header intact so the import still resolves) and unlocks the theme
  picker, which lists `~/.local/share/themes`, `~/.themes` and
  `/usr/share/themes` (Sweet-Dark stays installed as an unmanaged option).
  Peel refuses to overwrite an unmarked `Peel-Dark` directory and never removes
  one.
  On apply, the selected theme, icons, font and dark preference are written to
  both `gtk-3.0/settings.ini` and `gtk-4.0/settings.ini` and mirrored with
  `gsettings`, along with `org.gnome.desktop.interface accent-color` set to the
  supported accent nearest the palette primary (blue, teal, green, yellow,
  orange, red, pink, purple or slate; for example, a pink palette selects
  `pink`). Theme changes are never pushed into running apps: they appear the
  next time a GTK app launches or the session logs out. The generated theme is
  validated in isolated GTK3 and GTK4 subprocesses with `Gtk.CssProvider`;
  referenced assets must exist, selected-state text rules must contrast with
  their selection background, and core palette and libadwaita contrast pairs
  must pass, otherwise the apply is rejected and rolled back.
- **Qt (Kvantum)** — with the generated theme on (the default), Peel writes a
  full Kvantum theme to `~/.config/Kvantum/Peel/`:
  `Peel.kvconfig` keeps the installed `KvArcDark` layout options with every
  `[GeneralColors]` and section text colour rewritten from the Peel palette,
  and `Peel.svg` is recoloured with the same semantic mapping (including the
  darker titlebar shades, neutrals, gradients and accent/error/blue roles).
  KvArcDark provides solid windows and tooltips, and the generated config
  explicitly keeps `translucent_windows`, `blurring`, `popup_blurring` and
  `blur_translucent` off so panels never inherit LavandaDark's washed-out
  compositor translucency. The palette also drives the `highlight.text`
  choice so checks, radios and other solid glyphs on accent backgrounds stay
  readable, while translucent overlays follow the foreground. It writes
  `theme=Peel` under `[General]` in `~/.config/Kvantum/kvantum.kvconfig`,
  preserving any other keys. A marker in the theme tree records a hash of the
  palette, generator code and base KvArcDark files, so an apply that changes
  neither colours nor Kvantum settings reuses the existing tree. Turning the
  switch off removes only the marked `Peel` tree, leaves any unmarked
  directory untouched, and restores the `KvArcDark` theme selection if Peel
  was selected; Peel refuses to overwrite an unmarked `Peel` directory. Qt
  apps, including qBittorrent, pick up the theme on next launch (Peel never
  restarts them) and have no separate Peel style bundle; the hand-written
  `qt5ct.conf` / `qt6ct.conf` style-selection keys still choose Kvantum for
  Qt5/Qt6 and are not modified. Applied themes are validated as XML/SVG and
  INI, required `[GeneralColors]` keys and `#rrggbb` values must be present,
  core text, button, highlight, disabled and link contrast pairs must pass,
  and the SVG must contain the palette's window/accent/text colours and no
  stale KvArcDark accent/window colours, otherwise the apply is rejected and
  rolled back.
- **gtklock** — `config.ini` and `style.css` are generated, and the current
  wallpaper is copied to `~/.local/share/peel-settings/wallpaper/lock.jpg`.
  The generated `peel-lock.service` listens for the logind `Lock` signal, so
  both the Mango `SUPER+ALT+L` binding and the Eww lock button (which runs
  `loginctl lock-session`) start the same gtklock instance. The bridge never
  starts a second gtklock while one is already running.
- **SDDM** — a Peel copy of the Astronaut greeter is written under
  `/usr/share/sddm/themes/peel-astronaut`, and both
  `/etc/sddm.conf.d/20-peel.conf` and the `[Theme] Current=` key in
  `/etc/sddm.conf` select it. SDDM reads `/etc/sddm.conf` last, so the latter
  is required when the file overrides the drop-in. The original
  `/etc/sddm.conf` is backed up once as `/etc/sddm.conf.peel-backup` and
  restored when the switch is off. The existing `sddm-astronaut-theme` package
  stays untouched. SDDM and the active session are never restarted; the new
  theme appears at the next logout or reboot.
- **Limine** — a 1920×1080 JPEG replaces `/boot/EFI/limine/bg.jpg` and only the
  palette keys in `/boot/EFI/limine/limine.conf` are updated. Branding and the
  countdown use the Peel accent, help text uses the dim foreground, and the
  menu background is a 50% Peel background wash over the wallpaper. Boot
  entries, comments and the rest of the file are preserved. The first change
  stores an original copy as `limine.conf.peel-backup`, and turning the switch
  off restores it. Changes appear at the next reboot.
- **Wallpaper** — matugen derives a Material palette from the current Variety
  wallpaper and maps it onto Peel's palette and Mango colors. Material only
  exposes a few accent hues, so `red`/`green`/`yellow`/`blue`/`info` are rebuilt
  from fixed hue anchors, tinted by the wallpaper and contrast-checked against
  the background; `primary`/`secondary` stay the raw wallpaper accents. The
  lock, SDDM and Limine background copies are refreshed in the same run.

Every generated eww config carries a revision number. After restarting the
bar, the app checks that eww actually loaded that revision and that every
configured window is open, so a failed compile cannot leave the bar and the
settings window out of sync. If eww rejects the config, the previous generated
files and settings are restored and the bar is restarted with the old config.
Mango, fuzzel, Yazi, Strata and the peel command config TOML are validated
before anything is applied, along with the SwayNC JSON, the CopyQ theme INI,
the generated Neovim Lua, the GTK theme CSS/assets and contrast, the Kvantum
theme INI/SVG and
contrast, the gtklock INI/CSS and its background image, the staged SDDM theme
configuration/metadata, the Limine palette key syntax, the Floorp CSS
imports, its minimal palette variable block, the registered page-theme
extension whenever the Floorp profile is closed (a profile in use is allowed
to defer extension registration), and the dock `config.json`, palette token
definitions, service unit and daemon file.

## Bar supervision

`~/.config/systemd/user/eww-bar.service` owns the eww daemon. Mango starts it
with `systemctl --user restart eww-bar.service`, and systemd restarts it
automatically if eww crashes (for example in the GTK systray/dbusmenu code that
occasionally segfaults during window rebuilds). `ExecStartPost` reopens
`bar_0` and `bar_1`, and the weather poll ships a full `:initial` JSON value so
window rebuilds never see empty `${weather.*}` fields.

```sh
systemctl --user status eww-bar.service
journalctl --user -u eww-bar.service
```

The GUI Apply and the wallpaper sync share a lock, so two applies can never
restart the bar at the same time. eww hot-reloads config files as soon as they
are written, and that in-place reload is what used to crash while rebuilding the
systray, so when the bar itself changes Peel stops `eww-bar.service` first,
writes the generated files, and then starts it again. Applies that only touch
non-bar settings (launcher, dock, commands, notification daemon, apps, and so
on) leave the running bar untouched: the eww revision and the generated bar
files are preserved because their rendered content did not change, and
unchanged generated files are not rewritten. A runtime switch, a missing or
drifted bar config, or a stopped bar still goes through the full stop/start
cycle. If generation or the isolated compile check fails, the backup is
restored and the old bar is started instead.

## Bar runtime switch (experimental)

The **Bar runtime** dropdown at the top of the Bar page switches between the
stable eww bar (`"bar": {"runtime": "eww"}`, default) and the experimental
native GTK4 bar (`"bar": {"runtime": "gtk"}`). This is additive: eww's
configuration, generator and `eww-bar.service` remain in place, and all eww
outputs are still rendered alongside the GTK outputs so switching runtimes does
not depend on regenerating the other backend. The GTK bar owns only new paths:

- `~/.config/peel-bar/config.json` and `style.css`
- `~/.config/systemd/user/peel-bar.service` (`Conflicts=eww-bar.service`)
- `~/.cache/peel-bar/ready` (removed before start; written after mapping)

Applying a runtime change stops the old backend before writing generated
files, starts the target backend, and verifies the GTK bar's ready marker or
eww's revision/windows. Exactly one unit stays enabled: switching to GTK
disables `eww-bar.service`, and switching back disables `peel-bar.service`.
If the new backend fails to start, the previous settings/generated backup is
restored and the old backend is brought back. `peel doctor` follows the active
runtime for its expected bar unit and only requires `eww` on PATH in eww mode.

```sh
systemctl --user status peel-bar.service
journalctl --user -u peel-bar.service
```

The GTK bar reads the same generated module order and palette as eww. Clock
clicks open a `Gtk.Calendar` popup; layout clicks open the Mango layout chooser
and dispatch `mmsg dispatch setlayout,<name>`; and the right-hand status pill
opens the ported control center with Home, Wi-Fi, Bluetooth, Sound, Brightness,
Battery and Power pages plus the MPRIS now-playing card. The Notifications tile
and header bell on the home page open the notification drawer directly rather
than a separate page. Popups live on the compositor overlay layer with a
full-screen outside-click closer and close on `Escape`. Status comes from
stdlib probes in `peelbar/status/` so the parsers stay testable without a
display. Updates are event-driven: NetworkManager and PowerProfiles changes
arrive over the system D-Bus (`status/events.py`), BlueZ and UPower over their
D-Bus signals, audio from `pactl subscribe`, media from MPRIS D-Bus signals,
brightness from a fast local sysfs watcher, notifications from the Peel notify
client, and the timer follows `/tmp/timer_status.log` with `tail -F`.
`StatusMonitor` publishes these partial updates immediately; full shell probes
are only a slow fallback (30 s, 15 s while the control center is open), and
fresh event snapshots cannot be overwritten by a slower poll. Only the clock,
CPU/RAM/network-rate indicators (local `/proc` sampling every 1–2 s) and
weather (every 15 min) are periodic refreshes.

The GTK bar is still experimental: the system tray (`StatusNotifier`) is not
ported yet, so eww remains available as a fallback when the tray is required.
With `notifications.backend` set to `gtk`, native toasts, the drawer and
system HUDs work in both runtimes: the GTK bar embeds `PeelNotificationsUI`,
while eww runs the standalone `peel-notify-ui.service` overlay. With
`notifications.backend` set to `swaync`, the bar bell and the eww control
center delegate to `swaync-client` (`--toggle-panel`, `--open-panel`,
`--toggle-dnd`, `--close-all`) and SwayNC renders its own popups and panel.
The eww control center chooses its backend at runtime by reading
`settings.json`; its widgets call
`modules/bar/control-center/scripts/notify-ctl.py`, which uses the Peel daemon
D-Bus API in `gtk` mode and `swaync-client` in `swaync` mode, while
`get-swaync.py` streams the matching status shape.


## Notifications and system HUDs

`~/.config/systemd/user/peel-notify.service` runs the native Peel notification
daemon (`peelbar/notifications/daemon.py`) with the system Python. It owns
`org.freedesktop.Notifications` and exposes the Peel control API
`dev.ahmed.PeelNotify` at `/dev/ahmed/PeelNotify` (`GetState`, `SetDnd`,
`ToggleDnd`, `ClearAll`, `Dismiss`, `Activate`, `InvokeAction`, `Pause`,
`Resume`, `Refresh`, `RequestDrawer`, plus the `Changed` and
`DrawerRequested` signals). The generated unit declares
`Conflicts=swaync.service`.

`~/.config/systemd/user/peel-notify-ui.service` runs the standalone GTK
overlay (`peelbar/notifications/overlay.py`), which reuses
`PeelNotificationsUI` and the generated `~/.config/peel-bar` config/style. It
is enabled only when `bar.runtime` is `eww` and
`notifications.backend = "gtk"`. With `bar.runtime = "gtk"` the notification
UI is embedded in the bar and the standalone overlay is stopped/disabled;
with SwayNC it is also stopped/disabled because SwayNC owns popups.

The **Notifications** page in Peel Settings selects which service owns the
notification bus. **Peel (native)** is the default
(`notifications.backend = "gtk"`): Apply enables and starts
`peel-notify.service`, stops and disables `swaync.service`, and masks it so it
cannot be socket/unit activated. It also starts `peel-notify-ui.service` in
eww mode (and stops it in GTK mode). **SwayNC**
(`notifications.backend = "swaync"`): Apply stops and disables
`peel-notify.service` and `peel-notify-ui.service`, unmasks `swaync.service`,
enables it and starts it; SwayNC supplies its own panel/popups and both bars
proxy to `swaync-client`. Apply switches the backend after generated files are
written and restores the previous backend on failure. `peel bootstrap` follows
the same setting for login units, and `peel doctor` expects the selected unit
and flags an unselected daemon/overlay that is still active or enabled
(`fix_services` repairs both sides, including unmasking SwayNC).

- Freedesktop notifications support summary and body text (including basic
  markup), app icons, `image-data`/`image-path` images (stored as PNG files
  under the state directory), default-click activation, action buttons,
  urgency, timeouts, `replaces_id` replacement and `CloseNotification`.
- History and Do Not Disturb are written atomically to
  `$XDG_STATE_HOME/peel-notify/state.json` (default
  `~/.local/state/peel-notify/state.json`; override with `PEEL_NOTIFY_STATE`),
  so they survive daemon restarts and reboots. Up to 80 notifications are kept;
  the oldest entries and their stored images are evicted first. Closing or
  expiring a popup keeps the notification in history marked inactive, while
  dismissing or clearing removes it. A replacement reuses the id and becomes
  active again. Enabling DND pauses expiry deadlines until DND is turned off.
  Transient HUDs are never stored in history.
- Both bar runtimes render notifications as macOS-style top-right toasts (up
  to four stacked) and a top-right drawer opened from the bell in the
  control-center cluster or from the Notifications tile/header bell on the
  control-center home page. The bell badge shows the unread count, left-click
  opens the drawer and right-click toggles DND. Drawer cards are grouped by
  application and show the icon, title, body, relative time, action buttons,
  dismiss and clear controls. The drawer sizes to its contents and switches to
  a capped, scrollable list with a visible scrollbar when notifications would
  overflow the usable screen height. In eww mode these overlays are provided
  by `peel-notify-ui.service`.
- Top-center transient HUDs appear on the active monitor for keyboard layout
  (`mmsg watch keyboardlayout`), volume/mute and output-device changes
  (`pactl subscribe`), Bluetooth adapter/device changes (BlueZ D-Bus signals;
  connect/disconnect/enable changes always appear, while battery-only updates
  are coalesced into 5% steps), brightness changes (sysfs backlight polling)
  and power events such as AC
  plug/unplug, charging/full transitions and low/critical battery (UPower D-Bus
  signals with status-poll fallback). Events are debounced and coalesced with
  status-poll fallbacks, the initial state is suppressed, and each HUD hides
  itself after 1.8 s. “Sound” HUDs refer only to output volume/mute; Peel does
  not play notification sounds.

The daemon runs independently of the bar. In GTK mode the drawer, toasts and
HUDs live inside `peel-bar.service`; in eww mode `peel-notify-ui.service` runs
them as a standalone overlay. They require `notifications.backend = "gtk"`
(see above).

```sh
systemctl --user status peel-notify.service peel-notify-ui.service
journalctl --user -u peel-notify.service -u peel-notify-ui.service
gdbus call --session --dest dev.ahmed.PeelNotify \
  --object-path /dev/ahmed/PeelNotify \
  --method dev.ahmed.PeelNotify.GetState
peel notify "Title" "Body"
```

## Dock supervision

`~/.config/systemd/user/peel-dock.service` owns the dock daemon. It is
generated with the dock config and palette theme and restarts on failure;
Apply enables and starts it, or sends `SIGHUP` to reload configuration and
theme without restarting the process. Disabling the dock stops and disables the
service. `peel-dock/peel_dock.py` loads the `peel-dock/peeldock/` package and
gives each target monitor its own bottom layer-shell trigger plus floating
dock panel (in `All monitors` mode, every connected output gets one; otherwise
only the focused or pinned output does).
Running indicators come from `mmsg watch all-clients`, with focused-client and
monitor watchers keeping focus order and `Auto` / `All monitors` placement
current. Pinned items remain fixed in their configured order; unpinned running
windows are grouped into one icon per application, macOS style. Hovering an
app or client icon focuses or restores its most recent window and opens a
preview strip with one continuously refreshed, screen-aspect thumbnail card
per window (captured with `grim -T <foreign-toplevel-id>`), hovering a card
immediately focuses or restores that window, and clicking a card focuses it as
well. Each preview card has a pin button on the top left and
maximize, minimize and close buttons on the top right; pinning toggles the app
as a dock item in `settings.json` and rewrites the generated dock config.
Right-clicking a dock icon or preview card opens a
traditional vertical GTK context menu with Window State, Move to Tag and Move
to Monitor submenus plus copy-title, close and force-kill actions; clicking
outside dismisses it, and the preview stays open while the menu is shown. Hover
magnification grows icons in place without reflowing
the row, so pinned items do not drift under the pointer. Custom
commands run as single-line `/bin/sh -c` commands. The dock reads its generated
`config.json` and `theme.css` from `~/.config/peel-dock/` and writes no files of
its own.

```sh
systemctl --user status peel-dock.service
journalctl --user -u peel-dock.service
```

## Automatic wallpaper sync

Turn on *Update automatically* on the Wallpaper page. The app installs a
systemd user path unit that watches
`~/.config/variety/wallpaper/wallpaper.jpg.txt` and reapplies the palette when
Variety rotates the wallpaper:

```sh
systemctl --user status peel-wallpaper.path
journalctl --user -u peel-wallpaper.service
```

Variety's own scripts are not patched. The sync waits for the wallpaper
metadata and image to stop changing, then skips the run entirely when the image
hash and matugen options are unchanged, so Variety's duplicate triggers no
longer cause repeated bar restarts. The bar is stopped before the generated
files are rewritten, which avoids eww's crash-prone hot-reload path. When the
dock is enabled, its generated theme is refreshed too and the running service
is sent `SIGHUP` so the palette updates live. Failures roll back the generated
files and exit non-zero, which makes them visible in the journal instead of
silently leaving the old palette in place.

## SDDM, Limine and root sync

SDDM and Limine read system-owned files, so Peel stages their small generated
set under `~/.local/share/peel-settings/system/` and writes a `ready` marker
only after the rest of the apply has validated. Install the fixed-scope helper
once with:

```sh
sudo ~/.config/peel-settings/system/install-root-helper.sh
```

That installs `/usr/local/lib/peel-settings/peel-system-sync` plus the
`peel-system-sync.path` and `peel-system-sync.service` system units, seeds the
Peel Astronaut theme directory, and enables the path watcher. After that,
Apply and wallpaper sync update the SDDM theme and Limine boot menu
automatically, without another password prompt.

The helper only accepts the fixed staging filenames, checks that each is a
regular file owned by `ahmed`, rejects symlinks, and never executes staged
content. It writes files atomically and records its last result in
`/var/lib/peel-settings/system-sync.json`. It updates only
`/etc/sddm.conf.d/20-peel.conf`, the `[Theme] Current=` line in
`/etc/sddm.conf`, the Peel Astronaut theme directory and the Limine palette
keys plus wallpaper. SDDM is not restarted.

```sh
systemctl status peel-system-sync.path
journalctl -u peel-system-sync.service
```

## Manual use

```sh
cd ~/.config/peel-settings
peel generate                         # write every generated fragment
peel generate --print-settings        # show the sanitized settings
peel generate --restore-backup        # restore the last generated backup
peel generate --skip-hooks            # write files without touching includes
peel wallpaper                        # recolour from the current wallpaper
peel doctor                           # group health report
peel doctor --json                    # JSON report for scripts
peel doctor --category services       # limit the report to one category
peel doctor --fix-safe                # apply allowlisted safe fixes, recheck
peel doctor --fix-id fix_services     # run one allowlisted fix by id
peel doctor --sync-chezmoi-from       # pull and apply dotfiles from chezmoi repo
peel doctor --sync-chezmoi-to         # capture and push local dotfiles to repo
./gen_config.py                       # equivalent direct entry points
peel-settings --sync-wallpaper
python3 -m unittest discover -s tests -v  # run the health/doctor tests
```

## Presets

Drop a JSON file into `presets/`:

```json
{
  "name": "My Theme",
  "colors": {
    "primary": "#c50ed2",
    "secondary": "#00e8c6",
    "background": "#161925",
    "fg": "#b8b6b4",
    "info": "#0096b1",
    "warning": "#cc5500",
    "error": "#e6133e",
    "text_dim": "#6d707b",
    "green": "#a6e3a1",
    "yellow": "#f9e2af",
    "red": "#f38ba8",
    "orange": "#fab387",
    "blue": "#89b4fa",
    "bt_blue": "#017cf0"
  }
}
```

Selecting a preset applies it immediately across every target.

## Notes

- Monitor entries and their per-monitor module order live in
  `settings.json` under `monitors[].layout` (`left`, `center`, `right`). The
  Bar page edits the layout for each configured monitor; changing the monitor
  list itself still means editing the `monitors` array and pressing Apply.
  Generated windows are named after each monitor's `window` field.
- Display geometry lives separately under `settings.json` `displays[]` as
  Mango `monitor_rule` values (`name`, `enabled`, `width`, `height`, `refresh`,
  `x`, `y`, `scale`, `rr`, `vrr`, `primary`). The Displays page seeds unsaved
  rows from the live session and preserves rules for disconnected outputs so
  docked displays keep their layout.
- DroidCam settings live under `settings.json` `droidcam` (`mode`, `ip`,
  `port`, `size`, `device`, `record_dir`, `listen_preview`,
  `listen_record`). Stream connection is detected through the v4l2loopback
  `buffers` sysfs attribute; `droidcam-cli` is started video-only
  (`-nocontrols -v`) and the listener retries when the client exits or never
  produces a stream. The DroidCam desktop app's `~/.config/droidcam` is only
  read for default IP/port/size, and camera clips stay in `record_dir` (default
  `~/Videos/Peel`).
- Bar modules are assembled from the shared catalog in `peelgen/modules.py` and
  emitted into `modules/bar/_windows.generated.yuck` as `bar_layout_N` widgets.
  The legacy top-level `modules` map is a derived compatibility summary for one
  migration cycle, not the source of truth. The hand-written
  `modules/bar/widget.yuck` keeps only fixed helper widgets (`ram_usage`,
  `cpu_usage`, `system_tray`) and includes the generated windows.
- The eww config is a yolk egg (`~/.config/eww` is a symlink into
  `~/.config/yolk/eggs/eww`), so generated changes show up as yolk diffs.
- The generated SCSS filename must stay dot-free
  (`_generated_tokens.scss`): grass cannot resolve partials with a second dot,
  and a broken import leaves the whole bar unstyled.
- Floorp applies `chrome/userChrome.css` and `chrome/userContent.css` on start.
  Peel never restarts the browser, and it never edits `prefs.js` or `user.js`,
  so palette and page-theme changes show up the next time you open Floorp. If
  a chrome color refuses to change, the relevant Firefox variable may have
  moved in a new release; add an override below the import in
  `userChrome.css`. Page rules live in `peel-pages.css` as palette variables
  consumed by the local `peel-page-theme@peel.local` extension, whose Dark
  Reader engine styles pages dynamically; ignored domains are excluded through
  one generated regexp. If a site keeps its own styling or a page stays light
  after a palette change, first check that the extension was not deferred
  (close Floorp and Apply again), and add domains that need untouched styling
  under *Ignored sites* rather than editing generated files.
- The Peel Astronaut theme is a copy, not a modification, of
  `sddm-astronaut-theme`. Package updates to the original do not overwrite the
  Peel copy; re-run the installer if the upstream static QML files need
  refreshing.
- `SUPER+ALT+L` is generated only while the gtklock switch is on. If the
  logind bridge is disabled, `loginctl lock-session` no longer starts gtklock
  from the Eww button, but the Mango keybind still works.
