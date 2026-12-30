"""Command-line interface for Peel Settings and its command modules."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from peel import __version__
from peel.modules.launch_mod import run_launch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_SCRIPT = PROJECT_ROOT / "peel_settings.py"
GENERATE_SCRIPT = PROJECT_ROOT / "gen_config.py"


def run_doctor(*args, **kwargs):
    """Import the doctor on demand so `peel launch` skips unrelated modules."""
    from peel.modules.doctor_mod import run_doctor as impl

    return impl(*args, **kwargs)


def run_bootstrap(options, *args, **kwargs):
    """Import bootstrap on demand so `peel launch` skips unrelated modules."""
    from peel.bootstrap import run_bootstrap as impl

    return impl(options, *args, **kwargs)


def _settings_argv(
    settings: str | None,
    sync_wallpaper: bool = False,
    page: str | None = None,
    subtab: str | None = None,
) -> list[str]:
    argv = [
        str(Path(os.environ.get("PEEL_SETTINGS_SCRIPT", SETTINGS_SCRIPT)))
    ]
    if settings:
        argv.extend(["--settings", settings])
    if sync_wallpaper:
        argv.append("--sync-wallpaper")
    if page:
        argv.extend(["--page", page])
    if subtab:
        argv.extend(["--subtab", subtab])
    return argv


def _system_python() -> str:
    """Prefer the system Python, which has PyGObject/GTK available."""
    override = os.environ.get("PEEL_UI_PYTHON", "").strip()
    if override:
        return override
    system = Path("/usr/bin/python3")
    if system.is_file():
        return str(system)
    return shutil.which("python3") or sys.executable


def _run_settings(
    settings: str | None,
    sync_wallpaper: bool = False,
    page: str | None = None,
    subtab: str | None = None,
) -> int:
    argv = _settings_argv(settings, sync_wallpaper, page, subtab)
    script = Path(argv[0])
    if not script.is_file():
        print(
            f"Peel Settings script not found: {script}. "
            "Run this from the Peel Settings checkout.",
            file=sys.stderr,
        )
        return 1
    return subprocess.call([_system_python(), *argv])


def _generate(args: argparse.Namespace) -> int:
    """Run the project generator with the system Python (Pillow/GTK live there)."""
    argv: list[str] = []
    if args.settings:
        argv.extend(["--settings", args.settings])
    if args.revision is not None:
        argv.extend(["--revision", str(args.revision)])
    if args.restore_backup:
        argv.append("--restore-backup")
    if args.print_settings:
        argv.append("--print-settings")
    if args.skip_hooks:
        argv.append("--skip-hooks")
    if args.no_system_commit:
        argv.append("--no-system-commit")

    script = Path(os.environ.get("PEEL_GENERATE_SCRIPT", GENERATE_SCRIPT))
    if script.is_file():
        return subprocess.call([_system_python(), str(script), *argv])

    try:
        from peelgen.cli import main as generate_main
    except ImportError as exc:  # pragma: no cover - broken install
        print(f"peelgen is unavailable: {exc}", file=sys.stderr)
        return 1
    return generate_main(argv)


def build_parser() -> argparse.ArgumentParser:
    from peel.bootstrap import SUPPORTED_FAMILIES
    from peel.modules.screenshot_mod import MODES
    from peelgen import health

    parser = argparse.ArgumentParser(
        prog="peel",
        description=(
            "Peel: CLI interface for Peel Settings and its desktop command modules"
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # `peel settings` / `peel ui`
    settings_parser = subparsers.add_parser(
        "settings",
        aliases=["ui"],
        help="Open the Peel Settings GTK app",
    )
    settings_parser.add_argument(
        "--settings",
        default=None,
        help="Path to settings.json (defaults to Peel Settings' own file)",
    )
    settings_parser.add_argument(
        "--sync-wallpaper",
        action="store_true",
        help="derive the palette from the current Variety wallpaper and exit",
    )
    settings_parser.add_argument(
        "--page",
        default=None,
        help="open a Settings page directly (for example packages)",
    )
    settings_parser.add_argument(
        "--subtab",
        default=None,
        help="open a subtab within --page (for example manage)",
    )

    # `peel wallpaper`
    wallpaper_parser = subparsers.add_parser(
        "wallpaper",
        help="Syncing the palette from the current Variety wallpaper",
    )
    wallpaper_parser.add_argument(
        "--settings",
        default=None,
        help="Path to settings.json (defaults to Peel Settings' own file)",
    )

    # `peel generate`
    generate_parser = subparsers.add_parser(
        "generate",
        help="Regenerate Peel's generated configs from settings.json",
    )
    generate_parser.add_argument(
        "--settings", default=None, help="Path to settings.json"
    )
    generate_parser.add_argument(
        "--revision",
        type=int,
        default=None,
        help="Config revision written to eww; defaults to the current epoch ms",
    )
    generate_parser.add_argument(
        "--restore-backup",
        action="store_true",
        help="Restore generated files from the last backup and exit",
    )
    generate_parser.add_argument(
        "--print-settings",
        action="store_true",
        help="Print the sanitized settings as JSON and exit",
    )
    generate_parser.add_argument(
        "--skip-hooks",
        action="store_true",
        help="Write generated files without touching hand-written includes",
    )
    generate_parser.add_argument(
        "--no-system-commit",
        action="store_true",
        help="Stage SDDM/Limine files without signalling the root sync helper",
    )

    # `peel doctor`
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Diagnose Peel and system health, with optional safe fixes",
    )
    doctor_parser.add_argument(
        "--settings",
        default=None,
        help="Path to settings.json (defaults to Peel Settings' own file)",
    )
    doctor_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print the health report as JSON",
    )
    doctor_parser.add_argument(
        "--category",
        default=None,
        choices=health.CATEGORY_ORDER,
        help="Only show checks in one category",
    )
    doctor_parser.add_argument(
        "--fix-safe",
        action="store_true",
        help="Apply all safe fixes, re-run checks, and print the result",
    )
    doctor_parser.add_argument(
        "--fix-id",
        default=None,
        metavar="ID",
        help="Apply one allowlisted fix by id",
    )
    doctor_parser.add_argument(
        "--sync-chezmoi-from",
        action="store_true",
        help="Pull and apply the chezmoi dotfiles repository (overwrites local diffs)",
    )
    doctor_parser.add_argument(
        "--sync-chezmoi-to",
        action="store_true",
        help="Capture local dotfiles and push them to the chezmoi repository",
    )

    # `peel bootstrap`
    bootstrap_parser = subparsers.add_parser(
        "bootstrap",
        help=(
            "Restore packages, dotfiles, Peel and services on a fresh "
            "Arch, Fedora or Debian system"
        ),
    )
    bootstrap_parser.add_argument(
        "--distro",
        default="auto",
        choices=["auto", *SUPPORTED_FAMILIES],
        help="Target distro family (default: detect from /etc/os-release)",
    )
    bootstrap_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the commands and plan without changing anything",
    )
    bootstrap_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Apply the plan without asking for confirmation",
    )
    bootstrap_parser.add_argument(
        "--dotfiles-url",
        default=None,
        help="Git URL of the chezmoi dotfiles repository",
    )
    bootstrap_parser.add_argument(
        "--dotfiles-dir",
        default=None,
        help="Chezmoi source/checkout directory (default: ~/.local/share/chezmoi)",
    )
    bootstrap_parser.add_argument(
        "--age-key",
        default=None,
        help="chezmoi age identity path (default: ~/.config/chezmoi/key.txt)",
    )
    bootstrap_parser.add_argument(
        "--settings",
        default=None,
        help="Path to settings.json (defaults to the Peel Settings checkout)",
    )
    bootstrap_parser.add_argument(
        "--repo-dir",
        default=None,
        help="Explicit Peel Settings checkout to install and generate from",
    )
    bootstrap_parser.add_argument(
        "--skip-packages",
        action="store_true",
        help="Do not install distro packages",
    )
    bootstrap_parser.add_argument(
        "--skip-foreign",
        action="store_true",
        help="Do not install AUR/foreign packages on Arch",
    )
    bootstrap_parser.add_argument(
        "--core-only",
        action="store_true",
        help="Install only Peel's built-in core packages, not the dotfiles manifests",
    )
    bootstrap_parser.add_argument(
        "--skip-dotfiles",
        action="store_true",
        help="Do not clone or apply the chezmoi dotfiles",
    )
    bootstrap_parser.add_argument(
        "--skip-post-scripts",
        action="store_true",
        help="Skip the portable dotfiles post-apply scripts",
    )
    bootstrap_parser.add_argument(
        "--skip-peel",
        action="store_true",
        help="Do not install or update the Peel CLI",
    )
    bootstrap_parser.add_argument(
        "--skip-generate",
        action="store_true",
        help="Do not regenerate Peel outputs",
    )
    bootstrap_parser.add_argument(
        "--skip-root-helper",
        action="store_true",
        help="Do not install the fixed-scope SDDM/Limine root helper",
    )
    bootstrap_parser.add_argument(
        "--skip-services",
        action="store_true",
        help="Do not enable systemd user units",
    )
    bootstrap_parser.add_argument(
        "--skip-shell",
        action="store_true",
        help="Do not change the login shell to zsh",
    )

    # `peel bin`
    bin_parser = subparsers.add_parser(
        "bin", help="Create and install a new script in the configured folder"
    )
    bin_parser.add_argument(
        "name", nargs="?", default=None, help="Optional name of the script"
    )

    # `peel desktop`
    desk_parser = subparsers.add_parser(
        "desktop", help="Generate a .desktop file interactively"
    )
    desk_parser.add_argument(
        "name", nargs="?", default=None, help="Optional name of the application"
    )

    # `peel notify`
    notify_parser = subparsers.add_parser(
        "notify", help="Send system notification with duplicate suppression"
    )
    notify_parser.add_argument(
        "arg1", help="Notification summary/title or text"
    )
    notify_parser.add_argument(
        "arg2", nargs="?", default="", help="Optional body text"
    )
    notify_parser.add_argument(
        "-u",
        "--urgency",
        default=None,
        choices=["low", "normal", "critical"],
        help="Urgency level (default: configured urgency)",
    )
    notify_parser.add_argument(
        "-a", "--app-name", default=None, help="Specifies the app name"
    )
    notify_parser.add_argument(
        "-i",
        "--icon",
        default=None,
        help="Specifies an icon filename or stock icon to display",
    )

    # `peel launch`
    launch_parser = subparsers.add_parser(
        "launch",
        add_help=False,
        help="Open the configured launcher (Peel native or fuzzel)",
    )
    launch_parser.add_argument(
        "args",
        nargs=argparse.REMAINDER,
        help="arguments forwarded unchanged to the active launcher backend",
    )

    # `peel record`
    record_parser = subparsers.add_parser(
        "record", help="Screen recorder using wf-recorder and slurp"
    )
    record_parser.add_argument(
        "-q",
        "--quick",
        action="store_true",
        help="Quick mode: open slurp immediately, auto filename",
    )
    record_parser.add_argument(
        "-m",
        "--monitor",
        nargs="?",
        const="__AUTO__",
        default=None,
        help="Record whole monitor (optionally specify output name, e.g. HDMI-A-1 or eDP-1)",
    )

    # `peel screenshot`
    shot_parser = subparsers.add_parser(
        "screenshot", help="Wayland terminal-based screenshot tool"
    )
    shot_parser.add_argument(
        "mode", choices=list(MODES.keys()), help="Capture mode"
    )
    shot_parser.add_argument(
        "-m", "--monitor", default=None, help="Output name (e.g. DP-1)"
    )
    shot_parser.add_argument(
        "-d", "--delay", type=int, default=None, help="Delay in seconds"
    )
    shot_parser.add_argument(
        "--no-edit", action="store_true", help="Skip editor step"
    )
    shot_parser.add_argument(
        "--no-notify", action="store_true", help="Suppress notification"
    )
    shot_parser.add_argument(
        "--no-clipboard", action="store_true", help="Skip clipboard copy"
    )
    shot_parser.add_argument(
        "--no-save", action="store_true", help="Discard file (clipboard only)"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Forward every launcher flag untouched (including --help and dmenu
    # options) instead of letting argparse consume or reinterpret them.
    if raw_argv and raw_argv[0] == "launch":
        return run_launch(raw_argv[1:])
    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.command in ("settings", "ui"):
        return _run_settings(
            args.settings,
            args.sync_wallpaper,
            page=args.page,
            subtab=args.subtab,
        )
    if args.command == "wallpaper":
        return _run_settings(args.settings, True)
    if args.command == "generate":
        return _generate(args)
    if args.command == "doctor":
        return run_doctor(
            args.settings,
            as_json=args.as_json,
            category=args.category,
            fix_safe=args.fix_safe,
            fix_id=args.fix_id,
            sync_chezmoi_from=args.sync_chezmoi_from,
            sync_chezmoi_to=args.sync_chezmoi_to,
        )
    if args.command == "bootstrap":
        from peel.bootstrap import BootstrapOptions

        return run_bootstrap(
            BootstrapOptions(
                distro=args.distro,
                dotfiles_url=args.dotfiles_url,
                dotfiles_dir=(
                    Path(args.dotfiles_dir) if args.dotfiles_dir else None
                ),
                age_key=Path(args.age_key) if args.age_key else None,
                settings_path=(
                    Path(args.settings) if args.settings else None
                ),
                repo_dir=Path(args.repo_dir) if args.repo_dir else None,
                dry_run=args.dry_run,
                assume_yes=args.yes,
                skip_packages=args.skip_packages,
                skip_foreign=args.skip_foreign,
                core_only=args.core_only,
                skip_dotfiles=args.skip_dotfiles,
                skip_post_scripts=args.skip_post_scripts,
                skip_peel=args.skip_peel,
                skip_generate=args.skip_generate,
                skip_root_helper=args.skip_root_helper,
                skip_services=args.skip_services,
                skip_shell=args.skip_shell,
            )
        )
    if args.command == "bin":
        from peel.modules.bin_mod import create_bin_script

        create_bin_script(name=args.name)
    elif args.command == "desktop":
        from peel.modules.desk_mod import create_desktop_entry

        create_desktop_entry(name=args.name)
    elif args.command == "launch":
        return run_launch(args.args)
    elif args.command == "notify":
        from peel.modules.notify_mod import send_notification

        send_notification(
            summary=args.arg1,
            body=args.arg2,
            urgency=args.urgency,
            app_name=args.app_name,
            icon=args.icon,
        )
    elif args.command == "record":
        from peel.modules.record_mod import start_recording

        start_recording(quick=args.quick, monitor=args.monitor)
    elif args.command == "screenshot":
        from peel.modules.screenshot_mod import handle_screenshot

        handle_screenshot(
            mode=args.mode,
            monitor=args.monitor,
            delay=args.delay,
            no_edit=args.no_edit,
            no_notify=args.no_notify,
            no_clipboard=args.no_clipboard,
            no_save=args.no_save,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
