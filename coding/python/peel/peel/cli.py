import argparse
from peel.modules.bin_mod import create_bin_script
from peel.modules.desk_mod import create_desktop_entry
from peel.modules.notify_mod import send_notification
from peel.modules.record_mod import start_recording
from peel.modules.screenshot_mod import handle_screenshot, MODES


def main():
    parser = argparse.ArgumentParser(description="peel: Minimal utility manager for Arch and MangoWM")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # `peel bin`
    bin_parser = subparsers.add_parser("bin", help="Create and install a new script to ~/.local/bin")
    bin_parser.add_argument("name", nargs="?", default=None, help="Optional name of the script")

    # `peel desktop`
    desk_parser = subparsers.add_parser("desktop", help="Generate a .desktop file interactively")
    desk_parser.add_argument("name", nargs="?", default=None, help="Optional name of the application")

    # `peel notify`
    notify_parser = subparsers.add_parser("notify", help="Send system notification with duplicate suppression")
    notify_parser.add_argument("arg1", help="Notification summary/title or text")
    notify_parser.add_argument("arg2", nargs="?", default="", help="Optional body text")
    notify_parser.add_argument("-u", "--urgency", default="normal", choices=["low", "normal", "critical"], help="Urgency level")
    notify_parser.add_argument("-a", "--app-name", default=None, help="Specifies the app name")
    notify_parser.add_argument("-i", "--icon", default=None, help="Specifies an icon filename or stock icon to display")

    # `peel record`
    record_parser = subparsers.add_parser("record", help="Screen recorder using wf-recorder and slurp")
    record_parser.add_argument(
        "-q", "--quick",
        action="store_true",
        help="Quick mode: open slurp immediately, max quality, auto filename",
    )
    record_parser.add_argument(
        "-m", "--monitor",
        nargs="?",
        const="__AUTO__",
        default=None,
        help="Record whole monitor (optionally specify output name, e.g. HDMI-A-1 or eDP-1)",
    )

    # `peel screenshot`
    shot_parser = subparsers.add_parser("screenshot", help="Wayland terminal-based screenshot tool")
    shot_parser.add_argument("mode", choices=list(MODES.keys()), help="Capture mode")
    shot_parser.add_argument("-m", "--monitor", default=None, help="Output name (e.g. DP-1)")
    shot_parser.add_argument("-d", "--delay", type=int, default=None, help="Delay in seconds")
    shot_parser.add_argument("--no-edit", action="store_true", help="Skip editor step")
    shot_parser.add_argument("--no-notify", action="store_true", help="Suppress notification")
    shot_parser.add_argument("--no-clipboard", action="store_true", help="Skip clipboard copy")
    shot_parser.add_argument("--no-save", action="store_true", help="Discard file (clipboard only)")

    args = parser.parse_args()

    if args.command == "bin":
        create_bin_script(name=args.name)
    elif args.command == "desktop":
        create_desktop_entry(name=args.name)
    elif args.command == "notify":
        send_notification(summary=args.arg1, body=args.arg2, urgency=args.urgency, app_name=args.app_name, icon=args.icon)
    elif args.command == "record":
        start_recording(quick=args.quick, monitor=args.monitor)
    elif args.command == "screenshot":
        handle_screenshot(
            mode=args.mode,
            monitor=args.monitor,
            delay=args.delay,
            no_edit=args.no_edit,
            no_notify=args.no_notify,
            no_clipboard=args.no_clipboard,
            no_save=args.no_save
        )


if __name__ == "__main__":
    main()
