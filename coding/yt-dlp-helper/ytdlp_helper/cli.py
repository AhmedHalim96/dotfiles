import curses
import sys
from .utils import check_dependencies
from .downloader import fetch_playlist_info, execute_ytdl
from .tui import tui_wizard


def main():
    """Main CLI execution loop."""
    check_dependencies()

    initial_url = sys.argv[1] if len(sys.argv) > 1 else None
    if not initial_url:
        try:
            initial_url = input("Enter Video/Playlist URL: ").strip()
        except KeyboardInterrupt:
            print("\nExiting.")
            sys.exit(0)

    if not initial_url:
        print("Error: No URL provided.")
        sys.exit(1)

    playlist_title, videos = fetch_playlist_info(initial_url)
    if not videos:
        print("Error: Could not retrieve video/playlist info.")
        sys.exit(1)

    try:
        final_config = curses.wrapper(tui_wizard, initial_url, playlist_title, videos)
    except KeyboardInterrupt:
        print("\nExited script execution wrapper safely.")
        sys.exit(0)

    if final_config:
        execute_ytdl(final_config, playlist_title)


if __name__ == "__main__":
    main()
