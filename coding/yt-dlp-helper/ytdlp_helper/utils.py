import os
import shutil
import sys


def check_dependencies():
    """Ensure required system binaries exist in PATH."""
    if not shutil.which("yt-dlp"):
        print("Error: 'yt-dlp' is not installed or not in your PATH.")
        sys.exit(1)
    if not shutil.which("ffmpeg"):
        print(
            "Warning: 'ffmpeg' is not found. Time-slicing and format merging will fail."
        )


def sanitize_folder_name(name: str) -> str:
    """Clean a string to be safe for OS folder creation."""
    safe_name = "".join(c for c in name if c.isalnum() or c in (' ', '_', '-')).strip()
    return safe_name if safe_name else "Playlist_Download"
