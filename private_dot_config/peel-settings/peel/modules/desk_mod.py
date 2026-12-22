import os
import subprocess
import sys
import tempfile
from pathlib import Path

from peel.config import load_config

DEFAULT_TEMPLATE = """[Desktop Entry]
Type=Application
Name={name}
Exec=
Comment=
Terminal=false
Categories=Utility;
Keywords=
"""
DEFAULT_APPLICATIONS_DIR = "~/.local/share/applications"
DEFAULT_EDITOR = "nvim"

def get_editor(cfg: dict | None = None) -> str:
    """Returns the configured editor, then VISUAL/EDITOR, then nvim."""
    configured = str((cfg or {}).get("editor") or "").strip()
    if configured:
        return configured
    return os.environ.get("VISUAL") or os.environ.get("EDITOR") or DEFAULT_EDITOR

def desktop_content(
    name: str,
    cfg: dict,
    exec_cmd: str = "",
    comment: str = "",
    keywords: str = "",
) -> str:
    terminal = "true" if cfg.get("terminal", False) else "false"
    categories = str(cfg.get("categories") or "Utility;").strip() or "Utility;"
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={name}\n"
        f"Exec={exec_cmd}\n"
        f"Comment={comment}\n"
        f"Terminal={terminal}\n"
        f"Categories={categories}\n"
        f"Keywords={keywords}\n"
    )


def build_template(name: str, cfg: dict) -> str:
    return desktop_content(name, cfg)


def save_desktop_entry(name: str, content: str, cfg: dict) -> Path:
    app_dir = Path(
        cfg.get("applications_dir") or DEFAULT_APPLICATIONS_DIR
    ).expanduser()
    app_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{name.lower().replace(' ', '-')}.desktop"
    dest = app_dir / filename
    dest.write_text(content)
    return dest


def create_desktop_entry(name: str = None):
    cfg = load_config()["desktop"]

    # Prompt for name if not provided
    if not name:
        try:
            name = input("Enter application/desktop entry name: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nAborted.")
            return

    if not name:
        print("Error: Name cannot be empty.")
        return

    # Prepare template content
    template_content = build_template(name, cfg)

    # Create temporary file for editing
    with tempfile.NamedTemporaryFile(suffix=".desktop", mode="w+", delete=False) as tf:
        tf.write(template_content)
        temp_path = Path(tf.name)

    try:
        editor = get_editor(cfg)
        # Open editor for user interaction
        result = subprocess.run([editor, str(temp_path)])

        if result.returncode != 0:
            print(f"Editor exited with code {result.returncode}. Aborting.")
            return

        edited_content = temp_path.read_text()

        # Check if content was unchanged
        if edited_content.strip() == template_content.strip():
            print("No changes made to template. Entry discarded.")
            return

        dest = save_desktop_entry(name, edited_content, cfg)
        print(f"Desktop entry saved to {dest}")

    finally:
        # Clean up temporary file
        if temp_path.exists():
            temp_path.unlink()
