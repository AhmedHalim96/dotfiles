import curses


def get_text_input(stdscr, prompt_text: str) -> str:
    """Prompt the user for text input inside the curses UI."""
    curses.echo()
    curses.curs_set(1)
    while True:
        stdscr.clear()
        stdscr.addstr(1, 2, prompt_text, curses.A_BOLD)
        stdscr.addstr(3, 2, "> ")
        stdscr.refresh()

        user_input = stdscr.getstr(3, 4).decode("utf-8").strip()
        if user_input:
            curses.noecho()
            curses.curs_set(0)
            return user_input


def run_multiselect_menu(stdscr, title: str, options: list) -> list:
    """Display a multi-select checklist menu with a 'Select All' toggle option."""
    curses.curs_set(0)
    current_row = 0
    selected = set()

    while True:
        stdscr.clear()
        stdscr.addstr(1, 2, title, curses.A_BOLD | curses.A_UNDERLINE)
        stdscr.addstr(2, 2, "Controls: [↑/↓] Navigate | [SPACE] Toggle | [ENTER] Confirm", curses.A_DIM)

        height, width = stdscr.getmaxyx()
        max_display = height - 6

        start_idx = max(0, current_row - max_display // 2)
        end_idx = min(len(options), start_idx + max_display)
        start_idx = max(0, end_idx - max_display)

        for idx in range(start_idx, end_idx):
            y = 4 + (idx - start_idx)
            x = 4
            row_str = options[idx]

            if len(row_str) > width - 12:
                row_str = row_str[: width - 15] + "..."

            if idx == 0:
                is_checked = (len(selected) == len(options) - 1)
            else:
                is_checked = idx in selected

            checkbox = "[x]" if is_checked else "[ ]"
            display_str = f"{checkbox} {row_str}"

            if idx == current_row:
                stdscr.attron(curses.color_pair(1))
                stdscr.addstr(y, x, f"▶ {display_str}")
                stdscr.attroff(curses.color_pair(1))
            else:
                stdscr.addstr(y, x, f"  {display_str}")

        stdscr.refresh()
        key = stdscr.getch()

        if key == curses.KEY_UP and current_row > 0:
            current_row -= 1
        elif key == curses.KEY_DOWN and current_row < len(options) - 1:
            current_row += 1
        elif key == ord(' '):
            if current_row == 0:
                if len(selected) == len(options) - 1:
                    selected.clear()
                else:
                    selected = set(range(1, len(options)))
            else:
                if current_row in selected:
                    selected.remove(current_row)
                else:
                    selected.add(current_row)
        elif key in [curses.KEY_ENTER, 10, 13]:
            if not selected:
                selected.add(current_row)
            return sorted(list(selected))


def run_menu(stdscr, title: str, options: list) -> int:
    """Display a standard single-select menu and return the chosen index."""
    curses.curs_set(0)
    current_row = 0

    while True:
        stdscr.clear()
        stdscr.addstr(1, 2, title, curses.A_BOLD | curses.A_UNDERLINE)

        height, width = stdscr.getmaxyx()
        max_display = height - 5

        start_idx = max(0, current_row - max_display // 2)
        end_idx = min(len(options), start_idx + max_display)
        start_idx = max(0, end_idx - max_display)

        for idx in range(start_idx, end_idx):
            y = 3 + (idx - start_idx)
            x = 4
            row_str = options[idx]
            if len(row_str) > width - 8:
                row_str = row_str[: width - 11] + "..."

            if idx == current_row:
                stdscr.attron(curses.color_pair(1))
                stdscr.addstr(y, x, f"▶ {row_str}")
                stdscr.attroff(curses.color_pair(1))
            else:
                stdscr.addstr(y, x, f"  {row_str}")

        stdscr.refresh()
        key = stdscr.getch()

        if key == curses.KEY_UP and current_row > 0:
            current_row -= 1
        elif key == curses.KEY_DOWN and current_row < len(options) - 1:
            current_row += 1
        elif key in [curses.KEY_ENTER, 10, 13]:
            return current_row


def tui_wizard(stdscr, initial_url: str, playlist_title: str, videos: list) -> dict:
    """Main Curses UI Wizard Flow."""
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_WHITE)

    config = {}
    config["url"] = initial_url
    is_playlist = len(videos) > 1
    config["is_playlist"] = is_playlist

    # 1. Playlist Multi-Selection
    if is_playlist:
        menu_options = ["--- [SELECT / DESELECT ALL] ---"] + [v['title'] for v in videos]
        selected_indices = run_multiselect_menu(
            stdscr,
            f"Playlist Detected ({len(videos)} items). Select videos:",
            menu_options
        )

        actual_selected = [idx - 1 for idx in selected_indices if idx > 0]

        if len(actual_selected) == len(videos) or not actual_selected:
            config["playlist_items"] = None
        else:
            config["playlist_items"] = ",".join(str(idx + 1) for idx in actual_selected)
    else:
        config["playlist_items"] = None

    # 2. Resolution & Format Selection
    formats = [
        "Best Available Quality (Uncapped)",
        "1080p FullHD (bestvideo[height<=1080]+bestaudio)",
        "720p HD      (bestvideo[height<=720]+bestaudio)",
        "480p SD      (bestvideo[height<=480]+bestaudio)",
        "360p LowRes  (bestvideo[height<=360]+bestaudio)",
        "Audio Only   (Extract to MP3)",
    ]
    format_idx = run_menu(stdscr, "Select Video Resolution / Format:", formats)
    config["format_choice"] = format_idx

    # 3. Download Length (Skipped if playlist)
    if not is_playlist:
        lengths = ["Full Video", "Partial Video (Clip a specific section)"]
        length_idx = run_menu(stdscr, "Download Length:", lengths)

        if length_idx == 1:
            config["start_time"] = get_text_input(stdscr, "Start Time (e.g., 00:01:30 or 90):")
            config["end_time"] = get_text_input(stdscr, "End Time (e.g., 00:02:45 or 165):")
        else:
            config["start_time"] = None
    else:
        config["start_time"] = None

    # 4. Extras
    extras = [
        "None (Standard Download)",
        "Embed Subtitles (Auto & Manual)",
        "Remove Sponsors (SponsorBlock Integration)",
        "Both (Subtitles & SponsorBlock)",
    ]
    extras_idx = run_menu(stdscr, "Additional Features:", extras)
    config["extras_choice"] = extras_idx

    return config
