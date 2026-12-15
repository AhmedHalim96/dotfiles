#!/bin/sh
# Keep ~/.config/mimeapps.list pointing at desktop files that actually exist.
#
# The committed file can only contain stable names. Floorp generates a new
# `userapp-Floorp-XXXXXX.desktop` on every install, so this script rewrites
# just those volatile keys after the browser is installed.
set -u

source_dir="${CHEZMOI_SOURCE_DIR:-$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)}"
file="$HOME/.config/mimeapps.list"

[ -f "$file" ] || { echo "mime-defaults: $file missing, skipping" >&2; exit 0; }

python3 - "$file" <<'PY'
import glob
import os
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
home = Path.home()
apps = []

for base in (home / ".local/share/applications", Path("/usr/share/applications")):
    if not base.is_dir():
        continue
    for entry in sorted(base.glob("*.desktop")):
        name = entry.name.lower()
        if "floorp" not in name:
            continue
        try:
            text = entry.read_text(errors="ignore")
        except OSError:
            continue
        # Skip single-site-browser entries; we want the main browser.
        if "--start-ssb" in text:
            continue
        if re.search(r"^Exec=.*floorp", text, re.M):
            apps.append(entry.name)

text = path.read_text()
original = text

if apps:
    browser = apps[0]
    text = re.sub(r"userapp-Floorp-[A-Za-z0-9]+\.desktop", browser, text)
    text = re.sub(r"(?<![\w-])floorp-[0-9a-f-]{36}\.desktop", browser, text)
    if "text/html=" in text and browser not in text.split("text/html=")[1].split("\n")[0]:
        text = re.sub(r"^text/html=.*$", f"text/html={browser};", text, flags=re.M)
else:
    browser = None
    print("mime-defaults: no Floorp desktop file found; browser keys left as-is", file=sys.stderr)

# PDF: prefer Zathura when installed, otherwise leave the current choice.
zathura = None
for base in (home / ".local/share/applications", Path("/usr/share/applications")):
    candidate = base / "org.pwmt.zathura.desktop"
    if candidate.is_file():
        zathura = "org.pwmt.zathura.desktop"
        break
if zathura:
    if re.search(r"^application/pdf=", text, re.M):
        text = re.sub(r"^application/pdf=.*$", f"application/pdf={zathura};", text, flags=re.M)
    else:
        text = text.rstrip("\n") + f"\napplication/pdf={zathura};\n"

if text != original:
    path.write_text(text)
    print(f"mime-defaults: updated (browser={browser}, pdf={zathura or 'unchanged'})")
else:
    print("mime-defaults: already correct")
PY
