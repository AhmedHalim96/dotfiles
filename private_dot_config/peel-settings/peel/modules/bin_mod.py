import os
import subprocess
import tempfile
from pathlib import Path

from peel.config import load_config

DEFAULT_SHEBANG = "#!/usr/bin/env bash"
DEFAULT_SCRIPTS_DIR = "~/.local/bin"
DEFAULT_EDITOR = "nvim"

def get_editor(cfg: dict | None = None) -> str:
    """Returns the configured editor, then VISUAL/EDITOR, then nvim."""
    configured = str((cfg or {}).get("editor") or "").strip()
    if configured:
        return configured
    return os.environ.get("VISUAL") or os.environ.get("EDITOR") or DEFAULT_EDITOR

def script_template(cfg: dict) -> str:
    shebang = str(cfg.get("shebang") or DEFAULT_SHEBANG).strip() or DEFAULT_SHEBANG
    return shebang + "\n\n"


def save_bin_script(name: str, content: str, cfg: dict) -> Path:
    bin_dir = Path(cfg.get("scripts_dir") or DEFAULT_SCRIPTS_DIR).expanduser()
    bin_dir.mkdir(parents=True, exist_ok=True)
    dest = bin_dir / name
    if dest.exists() or dest.is_symlink():
        dest.unlink()
    dest.write_text(content)
    dest.chmod(0o755)
    return dest


def create_bin_script(name: str = None):
    cfg = load_config()["bin"]
    template = script_template(cfg)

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
        tf.write(template)
        temp_path = Path(tf.name)

    try:
        editor = get_editor(cfg)
        result = subprocess.run([editor, str(temp_path)])

        if result.returncode != 0:
            print(f"Editor exited with code {result.returncode}. Aborting.")
            return

        content = temp_path.read_text()

        # Check if file is empty or unchanged (just the default shebang)
        if not content.strip() or content.strip() == template.strip():
            print("Script is empty. Discarded.")
            return

        dest = save_bin_script(name, content, cfg)
        print(f"Script saved and made executable at {dest}")

    finally:
        if temp_path.exists():
            temp_path.unlink()
