import os
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_TEMPLATE = """[Desktop Entry]
Type=Application
Name={name}
Exec=
Comment=
Terminal=false
Categories=Utility;
Keywords=
"""

def get_editor() -> str:
    """Returns preferred editor from environment variables or defaults."""
    return os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nvim"

def create_desktop_entry(name: str = None):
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
    template_content = DEFAULT_TEMPLATE.format(name=name)

    # Create temporary file for editing
    with tempfile.NamedTemporaryFile(suffix=".desktop", mode="w+", delete=False) as tf:
        tf.write(template_content)
        temp_path = Path(tf.name)

    try:
        editor = get_editor()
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

        # Target directory setup
        app_dir = Path.home() / ".local" / "share" / "applications"
        app_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{name.lower().replace(' ', '-')}.desktop"
        dest = app_dir / filename

        dest.write_text(edited_content)
        print(f"Desktop entry saved to {dest}")

    finally:
        # Clean up temporary file
        if temp_path.exists():
            temp_path.unlink()
