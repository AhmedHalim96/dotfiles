"""Command-line entry point for the Peel generator."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .common import DEFAULT_SETTINGS
from .outputs import commit_system_stage, generate, restore_backup
from .schema import TargetDirs, load_settings


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS)
    parser.add_argument("--eww-dir", type=Path, default=TargetDirs().eww)
    parser.add_argument("--mango-dir", type=Path, default=TargetDirs().mango)
    parser.add_argument("--kitty-dir", type=Path, default=TargetDirs().kitty)
    parser.add_argument("--fuzzel-dir", type=Path, default=TargetDirs().fuzzel)
    parser.add_argument("--strata-dir", type=Path, default=TargetDirs().strata)
    parser.add_argument("--yazi-dir", type=Path, default=TargetDirs().yazi)
    parser.add_argument("--nvim-dir", type=Path, default=TargetDirs().nvim)
    parser.add_argument("--zed-dir", type=Path, default=TargetDirs().zed)
    parser.add_argument(
        "--starship-config",
        type=Path,
        default=TargetDirs().starship,
    )
    parser.add_argument("--copyq-dir", type=Path, default=TargetDirs().copyq)
    parser.add_argument("--kvantum-dir", type=Path, default=TargetDirs().kvantum)
    parser.add_argument("--swaync-dir", type=Path, default=TargetDirs().swaync)
    parser.add_argument("--dock-dir", type=Path, default=TargetDirs().dock)
    parser.add_argument("--launcher-dir", type=Path, default=TargetDirs().launcher)
    parser.add_argument("--peel-dir", type=Path, default=TargetDirs().peel)
    parser.add_argument("--gtklock-dir", type=Path, default=TargetDirs().gtklock)
    parser.add_argument(
        "--systemd-user-dir", type=Path, default=TargetDirs().systemd_user
    )
    parser.add_argument("--runtime-dir", type=Path, default=TargetDirs().runtime)
    parser.add_argument(
        "--applications-dir",
        type=Path,
        default=TargetDirs().applications,
        help="XDG applications directory for generated Settings search entries",
    )
    parser.add_argument("--floorp-base", type=Path, default=TargetDirs().floorp_base)
    parser.add_argument(
        "--floorp-dir",
        type=Path,
        default=None,
        help="explicit Floorp profile directory (defaults to profiles.ini)",
    )
    parser.add_argument(
        "--restore-backup",
        action="store_true",
        help="restore the generated files from the last backup",
    )
    parser.add_argument(
        "--revision",
        type=int,
        default=None,
        help="config revision written to eww; defaults to the current epoch ms",
    )
    parser.add_argument(
        "--print-settings",
        action="store_true",
        help="print the sanitized settings as JSON and exit",
    )
    parser.add_argument(
        "--skip-hooks",
        action="store_true",
        help="write generated files without touching hand-written includes",
    )
    parser.add_argument(
        "--no-system-commit",
        action="store_true",
        help="stage SDDM/Limine files without signalling the root sync helper",
    )
    parser.add_argument(
        "--preserve-bar-revision",
        action="store_true",
        help="keep the eww revision when bar outputs did not change",
    )
    args = parser.parse_args(argv)

    dirs = TargetDirs(
        eww=args.eww_dir.expanduser(),
        mango=args.mango_dir.expanduser(),
        kitty=args.kitty_dir.expanduser(),
        fuzzel=args.fuzzel_dir.expanduser(),
        strata=args.strata_dir.expanduser(),
        yazi=args.yazi_dir.expanduser(),
        nvim=args.nvim_dir.expanduser(),
        zed=args.zed_dir.expanduser(),
        starship=args.starship_config.expanduser(),
        copyq=args.copyq_dir.expanduser(),
        kvantum=args.kvantum_dir.expanduser(),
        swaync=args.swaync_dir.expanduser(),
        dock=args.dock_dir.expanduser(),
        launcher=args.launcher_dir.expanduser(),
        peel=args.peel_dir.expanduser(),
        gtklock=args.gtklock_dir.expanduser(),
        systemd_user=args.systemd_user_dir.expanduser(),
        runtime=args.runtime_dir.expanduser(),
        applications=args.applications_dir.expanduser(),
        floorp_base=args.floorp_base.expanduser(),
        floorp=args.floorp_dir.expanduser() if args.floorp_dir else None,
    )

    if args.restore_backup:
        count = restore_backup(dirs)
        print(f"restored {count} generated file(s)")
        return 0 if count else 1

    settings = load_settings(args.settings.expanduser())
    if args.print_settings:
        print(json.dumps(settings, indent=2))
        return 0

    revision = args.revision if args.revision is not None else int(time.time() * 1000)
    written, hooks = generate(
        settings,
        dirs,
        revision,
        install_hooks_too=not args.skip_hooks,
        preserve_bar_revision=args.preserve_bar_revision,
    )
    for path in written:
        print(path)
    for hook in hooks:
        print(f"hook: {hook}")
    if not args.no_system_commit:
        ready = commit_system_stage(dirs, revision)
        print(ready)
    return 0
