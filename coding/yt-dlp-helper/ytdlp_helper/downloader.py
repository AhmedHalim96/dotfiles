import os
import subprocess
import yt_dlp
from .utils import sanitize_folder_name  # Notice the relative import, just like TS: import { ... } from './utils'


def fetch_playlist_info(url: str):
    """Fetch video titles, entries, and playlist title without downloading media."""
    print("\033[1;33m[yt-dlp-helper]\033[0m Fetching metadata... please wait.")
    ydl_opts = {
        "extract_flat": True,
        "skip_download": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                return None, None

            playlist_title = info.get("title", "Download")

            if "entries" not in info:
                return playlist_title, [{"id": info.get("id"), "title": info.get("title")}]

            entries = []
            for entry in info["entries"]:
                if entry:
                    entries.append({
                        "id": entry.get("id"),
                        "title": entry.get("title", "Unknown Title")
                    })
            return playlist_title, entries
    except Exception as e:
        print(f"Error fetching playlist info: {e}")
        return None, None


def execute_ytdl(config: dict, playlist_title: str):
    """Build and execute the yt-dlp command based on user configuration."""
    cmd = ["yt-dlp"]

    if config.get("is_playlist"):
        safe_folder = sanitize_folder_name(playlist_title)
        os.makedirs(safe_folder, exist_ok=True)
        output_template = os.path.join(safe_folder, "%(title)s.%(ext)s")
        cmd.extend(["-o", output_template])

    if config.get("playlist_items"):
        cmd.extend(["--playlist-items", config["playlist_items"]])

    f_choice = config["format_choice"]
    if f_choice == 0:
        cmd.extend(["-f", "bestvideo+bestaudio/best"])
    elif f_choice == 1:
        cmd.extend(["-f", "bestvideo[height<=1080]+bestaudio/best"])
    elif f_choice == 2:
        cmd.extend(["-f", "bestvideo[height<=720]+bestaudio/best"])
    elif f_choice == 3:
        cmd.extend(["-f", "bestvideo[height<=480]+bestaudio/best"])
    elif f_choice == 4:
        cmd.extend(["-f", "bestvideo[height<=360]+bestaudio/best"])
    elif f_choice == 5:
        cmd.extend(["-x", "--audio-format", "mp3"])

    if config.get("start_time") and config.get("end_time"):
        time_section = f"*{config['start_time']}-{config['end_time']}"
        cmd.extend(["--download-sections", time_section])

    extras = config["extras_choice"]
    if extras in [1, 3]:
        cmd.extend(["--write-auto-subs", "--write-subs", "--embed-subs"])
    if extras in [2, 3]:
        cmd.extend(["--sponsorblock-remove", "all"])

    cmd.extend(["--embed-metadata", "--embed-thumbnail"])
    cmd.append(config["url"])

    os.system("cls" if os.name == "nt" else "clear")
    print(f"\033[1;34m[yt-dlp-helper]\033[0m Executing command: \n$ {' '.join(cmd)}\n")

    try:
        subprocess.run(cmd)
    except KeyboardInterrupt:
        print("\n\nDownload cancelled by user.")
