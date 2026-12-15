#!/bin/sh
# Keep ~/.config/mimeapps.list pointing at desktop files that actually exist.
#
# The committed file can only contain stable names. GLib auto-generates
# `userapp-<App>-<random>.desktop` entries (Floorp and Evolution do this on
# every reinstall), so this script rewrites those tokens to the real package
# desktop file, then refreshes the PDF handler.
#
# Only stable names are ever written, so repeated runs are no-ops.
set -u

file="$HOME/.config/mimeapps.list"
[ -f "$file" ] || { echo "mime-defaults: $file missing, skipping" >&2; exit 0; }

python3 - "$file" <<'PY'
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
home = Path.home()

APP_DIRS = (Path("/usr/share/applications"), home / ".local/share/applications")


def desktop_fields(entry):
    """Return (Name, Exec) for a desktop file, or None."""
    try:
        text = entry.read_text(errors="ignore")
    except OSError:
        return None
    name = None
    exec_line = ""
    for line in text.splitlines():
        if not name and line.startswith("Name="):
            name = line[len("Name="):].strip()
        elif not exec_line and line.startswith("Exec="):
            exec_line = line[len("Exec="):].strip()
    if not name:
        return None
    return name, exec_line


def installed_desktops():
    """Map lookup keys to desktop ids, preferring /usr/share entries."""
    by_name = {}
    by_binary = {}
    for base in APP_DIRS:
        if not base.is_dir():
            continue
        for entry in sorted(base.glob("*.desktop")):
            if entry.name.startswith("userapp-") or entry.name.endswith("-Default.desktop"):
                continue
            fields = desktop_fields(entry)
            if not fields:
                continue
            name, exec_line = fields
            binary = ""
            if exec_line:
                binary = Path(exec_line.split()[0]).name
            by_name.setdefault(name.casefold(), []).append((entry.name, binary))
            if binary:
                by_binary.setdefault(binary, []).append(entry.name)
    return by_name, by_binary


def resolve(token, by_name, by_binary):
    """Resolve userapp-<Label>-<rand>.desktop to a stable desktop id."""
    match = re.match(r"userapp-(.+)-[A-Za-z0-9]{4,10}\.desktop$", token)
    if not match:
        return None
    label = match.group(1).strip()

    for name, binary in by_name.get(label.casefold(), []):
        if name.startswith("userapp-"):
            continue
        return name

    # Fallback: match the label against the Exec binary name.
    slug = label.casefold().replace(" ", "")
    for binary, names in by_binary.items():
        if binary.casefold().replace(" ", "").startswith(slug):
            return names[0]
    return None


def parse_sections(text):
    order, sections = [], {}
    current = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1]
            if current not in sections:
                sections[current] = {}
                order.append(current)
            continue
        if "=" in stripped and current is not None:
            key, value = stripped.split("=", 1)
            values = [v for v in value.split(";") if v]
            sections[current].setdefault(key.strip(), []).extend(values)
    return order, sections


def rewrite_values(sections, by_name, by_binary):
    changed = False
    for entries in sections.values():
        for key, values in entries.items():
            new_values = []
            for value in values:
                resolved = resolve(value, by_name, by_binary)
                if resolved:
                    changed = changed or resolved != value
                    value = resolved
                if value not in new_values:
                    new_values.append(value)
            entries[key] = new_values
    return changed


def main():
    order, sections = parse_sections(path.read_text())
    by_name, by_binary = installed_desktops()
    changed = rewrite_values(sections, by_name, by_binary)

    # PDF: prefer Zathura when its desktop file is installed.
    pdf = "org.pwmt.zathura.desktop"
    if any((base / pdf).is_file() for base in APP_DIRS):
        defaults = sections.setdefault("Default Applications", {})
        if "Default Applications" not in order:
            order.append("Default Applications")
        if defaults.get("application/pdf") != [pdf]:
            defaults["application/pdf"] = [pdf]
            changed = True

    print("mime-defaults: " + ("updated" if changed else "already correct"))
    if not changed:
        return

    out = []
    for section in order:
        out.append(f"[{section}]")
        for key, values in sections[section].items():
            out.append(f"{key}={';'.join(values)};")
        out.append("")
    path.write_text("\n".join(out))

    for section in order:
        for key, values in sections[section].items():
            for value in values:
                if value.startswith("userapp-"):
                    print(f"mime-defaults: unresolved {value} ({key})", file=sys.stderr)


main()
PY
