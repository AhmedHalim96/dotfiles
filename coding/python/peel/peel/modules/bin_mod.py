import os
import subprocess
import tempfile
from pathlib import Path

DEFAULT_SHEBANG = "#!/usr/bin/env bash\n\n"

def get_editor() -> str:
    """Returns preferred editor from environment variables or defaults."""
    return os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nvim"

def create_bin_script(name: str = None):
    # Prompt for script name if not provided
    if not name:
        try:
            name = input("Enter script name: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nAborted.")
            return

    if not name:
        print("Error: Script name cannot be empty.")
        return

    # Create temporary file pre-loaded with a shebang
    with tempfile.NamedTemporaryFile(suffix="", mode="w+", delete=False) as tf:
        tf.write(DEFAULT_SHEBANG)
        temp_path = Path(tf.name)

    try:
        editor = get_editor()
        result = subprocess.run([editor, str(temp_path)])

        if result.returncode != 0:
            print(f"Editor exited with code {result.returncode}. Aborting.")
            return

        content = temp_path.read_text()

        # Check if file is empty or unchanged (just the default shebang)
        if not content.strip() or content.strip() == DEFAULT_SHEBANG.strip():
            print("Script is empty. Discarded.")
            return

        bin_dir = Path.home() / ".local" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)

        dest = bin_dir / name

        if dest.exists() or dest.is_symlink():
            dest.unlink()

        dest.write_text(content)
        dest.chmod(0o755)
        print(f"Script saved and made executable at {dest}")

    finally:
        if temp_path.exists():
            temp_path.unlink()
