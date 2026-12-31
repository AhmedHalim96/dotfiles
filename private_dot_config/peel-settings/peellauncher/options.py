"""Fuzzel-compatible command-line parsing and configuration for Peel Launcher.

This module is stdlib-only so option parsing, config checks and dmenu
pipelines can be tested without GTK or a display. Explicit CLI flags always
override ``--override`` values, which in turn override an INI/JSON config.
"""

from __future__ import annotations

import copy
import json
import os
import shlex
from dataclasses import dataclass, field, fields
from pathlib import Path

ANCHORS = (
    "top-left",
    "top",
    "top-right",
    "left",
    "center",
    "right",
    "bottom-left",
    "bottom",
    "bottom-right",
)
LAYERS = ("top", "overlay")
DEFAULT_PROMPT_APPS = "❯"
DEFAULT_PROMPT_DMENU = "> "


class UsageError(Exception):
    """A command-line or config error suitable for printing to stderr."""


@dataclass
class LauncherOptions:
    mode: str = "apps"
    dmenu0: bool = False
    prompt: str | None = None
    placeholder: str | None = None
    hide_prompt: bool = False
    lines: int | None = None
    width_chars: int | None = None
    no_icons: bool = False
    password: bool = False
    font: str | None = None
    icon_theme: str | None = None
    output: str | None = None
    anchor: str | None = None
    x_margin: int = 0
    y_margin: int = 0
    layout_explicit: bool = False
    list_executables: bool = False
    no_run_if_empty: bool = False
    index: bool = False
    only_match: bool = False
    minimal_lines: bool = False
    auto_select: bool = False
    select: str | None = None
    select_index: int | None = None
    search: str | None = None
    prompt_only: bool = False
    launch_prefix: tuple[str, ...] = ()
    terminal: tuple[str, ...] = ()
    config_path: str | None = None
    overrides: tuple[str, ...] = ()
    check_config: bool = False
    with_nth: str | None = None
    accept_nth: str | None = None
    match_nth: str | None = None
    nth_delimiter: str = "\t"
    match_fields: tuple[str, ...] | None = None
    show_actions: bool = False
    cache_path: str | None = None
    namespace: str = "peel-launcher"
    layer: str | None = None
    show_help: bool = False
    show_version: bool = False
    explicit: set[str] = field(default_factory=set, repr=False, compare=False)


def _assign(opts: LauncherOptions, name: str, value) -> None:
    setattr(opts, name, value)
    opts.explicit.add(name)


def _parse_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    lowered = str(value).strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    raise UsageError(f"error: invalid boolean value: {value}")


def _parse_int(value, option: str, minimum: int | None = None) -> int:
    try:
        number = int(str(value).strip(), 10)
    except (TypeError, ValueError) as exc:
        raise UsageError(f"error: {option}: invalid integer: {value}") from exc
    if minimum is not None and number < minimum:
        raise UsageError(
            f"error: {option}: value must be at least {minimum}: {value}"
        )
    return number


def _validate_anchor(value: str) -> str:
    anchor = str(value).strip().lower()
    if anchor not in ANCHORS:
        raise UsageError(
            f"error: --anchor: invalid anchor: {value} "
            f"(choose from {', '.join(ANCHORS)})"
        )
    return anchor


def _validate_layer(value: str) -> str:
    layer = str(value).strip().lower()
    if layer not in LAYERS:
        raise UsageError(
            f"error: --layer: invalid layer: {value} "
            f"(choose from {', '.join(LAYERS)})"
        )
    return layer


def _parse_nth_delimiter(value: str) -> str:
    text = "\t" if value == "\\t" else str(value)
    if len(text) != 1 or not text.isascii():
        raise UsageError(
            "error: --nth-delimiter: must be a single ASCII character: "
            f"{value}"
        )
    return text


def _validate_dpi_aware(value: str) -> None:
    if str(value).strip().lower() not in ("auto", "no", "yes"):
        raise UsageError(
            "error: --dpi-aware: must be one of 'auto', 'no', or 'yes': "
            f"{value}"
        )


def _shlex_value(value: str, option: str) -> tuple[str, ...]:
    try:
        return tuple(shlex.split(str(value)))
    except ValueError as exc:
        raise UsageError(f"error: {option}: {exc}") from exc


MATCH_FIELD_NAMES = (
    "filename",
    "name",
    "generic",
    "exec",
    "categories",
    "keywords",
    "comment",
)


def parse_match_fields(value) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        pieces = [str(item).strip() for item in value]
    else:
        text = str(value or "").strip()
        pieces = [piece for piece in text.replace(",", " ").split() if piece]
    fields: list[str] = []
    for piece in pieces:
        if not piece:
            continue
        if piece not in MATCH_FIELD_NAMES:
            raise UsageError(
                "error: --fields: invalid field name: must be one of "
                + ", ".join(MATCH_FIELD_NAMES)
                + f": {piece}"
            )
        if piece not in fields:
            fields.append(piece)
    return tuple(fields)


def _set_anchor(opts: LauncherOptions, value: str) -> None:
    _assign(opts, "anchor", _validate_anchor(value))
    _assign(opts, "layout_explicit", True)


def _set_x_margin(opts: LauncherOptions, value: str) -> None:
    _assign(opts, "x_margin", _parse_int(value, "--x-margin"))
    _assign(opts, "layout_explicit", True)


def _set_y_margin(opts: LauncherOptions, value: str) -> None:
    _assign(opts, "y_margin", _parse_int(value, "--y-margin"))
    _assign(opts, "layout_explicit", True)


def _set_width_chars(opts: LauncherOptions, value: str) -> None:
    _assign(opts, "width_chars", _parse_int(value, "--width", 0))


def _set_lines(opts: LauncherOptions, value: str) -> None:
    _assign(opts, "lines", _parse_int(value, "--lines", 0))


# Long options that take a value and map directly to a LauncherOptions field.
_LONG_VALUE_FIELDS = {
    "prompt": "prompt",
    "placeholder": "placeholder",
    "search": "search",
    "font": "font",
    "icon-theme": "icon_theme",
    "output": "output",
    "select": "select",
    "with-nth": "with_nth",
    "accept-nth": "accept_nth",
    "match-nth": "match_nth",
    "cache": "cache_path",
    "namespace": "namespace",
    "config": "config_path",
}

_LONG_VALUE_SPECIAL = {
    "width": lambda o, v: _set_width_chars(o, v),
    "lines": lambda o, v: _set_lines(o, v),
    "anchor": lambda o, v: _set_anchor(o, v),
    "x-margin": lambda o, v: _set_x_margin(o, v),
    "y-margin": lambda o, v: _set_y_margin(o, v),
    "select-index": lambda o, v: _assign(
        o, "select_index", _parse_int(v, "--select-index", 0)
    ),
    "layer": lambda o, v: _assign(o, "layer", _validate_layer(v)),
    "nth-delimiter": lambda o, v: _assign(
        o, "nth_delimiter", _parse_nth_delimiter(v)
    ),
    "launch-prefix": lambda o, v: _assign(
        o, "launch_prefix", _shlex_value(v, "--launch-prefix")
    ),
    "terminal": lambda o, v: _assign(
        o, "terminal", _shlex_value(v, "--terminal")
    ),
    "dpi-aware": lambda o, v: _validate_dpi_aware(v),
    "fields": lambda o, v: _assign(o, "match_fields", parse_match_fields(v)),
    "override": lambda o, v: _append_override(o, v),
}

_LONG_BOOL_SPECIAL = {
    "dmenu": lambda o: _assign(o, "mode", "dmenu"),
    "dmenu0": lambda o: (
        _assign(o, "mode", "dmenu"),
        _assign(o, "dmenu0", True),
    ),
    "index": lambda o: _assign(o, "index", True),
    "no-run-if-empty": lambda o: _assign(o, "no_run_if_empty", True),
    "hide-prompt": lambda o: _assign(o, "hide_prompt", True),
    "no-icons": lambda o: _assign(o, "no_icons", True),
    "show-icons": lambda o: _assign(o, "no_icons", False),
    "list-executables-in-path": lambda o: _assign(
        o, "list_executables", True
    ),
    "only-match": lambda o: _assign(o, "only_match", True),
    "minimal-lines": lambda o: _assign(o, "minimal_lines", True),
    "auto-select": lambda o: _assign(o, "auto_select", True),
    "show-actions": lambda o: _assign(o, "show_actions", True),
    "check-config": lambda o: _assign(o, "check_config", True),
    "help": lambda o: _assign(o, "show_help", True),
    "version": lambda o: _assign(o, "show_version", True),
}

# Recognized fuzzel flags we accept for drop-in compatibility. Styling and
# unrelated layout knobs are ignored because Peel's generated theme owns them.
_IGNORED_LONG_VALUES = {
    "mesg",
    "mesg-mode",
    "tabs",
    "horizontal-pad",
    "vertical-pad",
    "inner-pad",
    "background",
    "background-color",
    "text-color",
    "prompt-color",
    "placeholder-color",
    "message-color",
    "input-color",
    "match-color",
    "selection-color",
    "selection-text-color",
    "selection-match-color",
    "selection-radius",
    "counter-color",
    "border-width",
    "border-radius",
    "border-color",
    "match-mode",
    "fuzzy-min-length",
    "fuzzy-max-length-discrepancy",
    "fuzzy-max-distance",
    "line-height",
    "letter-spacing",
    "keyboard-focus",
    "render-workers",
    "match-workers",
    "delayed-filter-ms",
    "delayed-filter-limit",
    "scaling-filter",
    "log-level",
}

_IGNORED_LONG_OPTIONAL = {
    "log-colorize",
    "filter-desktop",
}

_IGNORED_LONG_BOOLS = {
    "use-bold",
    "gamma-correct",
    "hide-before-typing",
    "counter",
    "no-sort",
    "no-mouse",
    "no-exit-on-keyboard-focus-loss",
    "print-timing-info",
    "log-no-syslog",
}

_SHORT_BOOLS = {
    "d": lambda o: _assign(o, "mode", "dmenu"),
    "i": lambda o: None,
    "R": lambda o: _assign(o, "no_run_if_empty", True),
    "I": lambda o: _assign(o, "no_icons", True),
    "v": lambda o: _assign(o, "show_version", True),
    "h": lambda o: _assign(o, "show_help", True),
}

_SHORT_VALUES = {
    "p": lambda o, v: _assign(o, "prompt", v),
    "f": lambda o, v: _assign(o, "font", v),
    "o": lambda o, v: _assign(o, "output", v),
    "n": lambda o, v: _assign(o, "namespace", v),
    "F": lambda o, v: _assign(o, "match_fields", parse_match_fields(v)),
    "T": lambda o, v: _assign(o, "terminal", _shlex_value(v, "--terminal")),
    "l": lambda o, v: _set_lines(o, v),
    "w": lambda o, v: _set_width_chars(o, v),
    "a": lambda o, v: _set_anchor(o, v),
    "x": lambda o, v: None,
    "y": lambda o, v: None,
    "P": lambda o, v: None,
    "b": lambda o, v: None,
    "t": lambda o, v: None,
    "m": lambda o, v: None,
    "s": lambda o, v: None,
    "S": lambda o, v: None,
    "M": lambda o, v: None,
    "B": lambda o, v: None,
    "r": lambda o, v: None,
    "C": lambda o, v: None,
    "D": lambda o, v: _validate_dpi_aware(v),
}



def _append_override(opts: LauncherOptions, value: str) -> None:
    opts.overrides = (*opts.overrides, value)
    opts.explicit.add("overrides")


def _set_prompt_only(opts: LauncherOptions, value) -> None:
    _assign(opts, "prompt", value)
    _assign(opts, "prompt_only", True)


_LONG_VALUE_SPECIAL["prompt-only"] = lambda o, v: _set_prompt_only(o, v)


def _take_long_value(
    args: list[str], index: int, name: str, inline: str | None
) -> tuple[str, int]:
    if inline is not None:
        return inline, index
    if index + 1 >= len(args):
        raise UsageError(f"error: --{name}: missing argument")
    return args[index + 1], index + 1


def parse_args(argv: list[str] | None = None) -> LauncherOptions:
    """Parse fuzzel-style argv. Raises :class:`UsageError` on bad input."""
    args = list(argv or [])
    opts = LauncherOptions()
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            remaining = args[index + 1 :]
            if remaining:
                raise UsageError(
                    f"error: unexpected argument: {remaining[0]}"
                )
            break
        if arg.startswith("--") and len(arg) > 2:
            body = arg[2:]
            name, sep, inline = body.partition("=")
            if not sep:
                inline = None
            if name in _LONG_BOOL_SPECIAL:
                if inline is not None:
                    raise UsageError(
                        f"error: --{name}: option does not take an argument"
                    )
                _LONG_BOOL_SPECIAL[name](opts)
            elif name in _IGNORED_LONG_BOOLS:
                if inline is not None:
                    raise UsageError(
                        f"error: --{name}: option does not take an argument"
                    )
            elif name in _LONG_VALUE_FIELDS:
                value, index = _take_long_value(args, index, name, inline)
                _assign(opts, _LONG_VALUE_FIELDS[name], value)
            elif name in _LONG_VALUE_SPECIAL:
                value, index = _take_long_value(args, index, name, inline)
                _LONG_VALUE_SPECIAL[name](opts, value)
            elif name in _IGNORED_LONG_VALUES:
                _value, index = _take_long_value(args, index, name, inline)
            elif name == "password":
                if inline is not None and len(inline) > 1:
                    raise UsageError(
                        "error: --password: password character must be a "
                        "single character"
                    )
                _assign(opts, "password", True)
            elif name in _IGNORED_LONG_OPTIONAL:
                # Only consume an explicit ``=value`` form; the bare form uses
                # its default and must not swallow the next option.
                if name == "filter-desktop" and inline is not None:
                    if inline.lower() != "no":
                        raise UsageError(
                            "error: --filter-desktop: invalid option: "
                            f"{inline}"
                        )
                elif name == "log-colorize" and inline is not None:
                    if inline.lower() not in ("never", "always", "auto"):
                        raise UsageError(
                            "error: --log-colorize: invalid option: "
                            f"{inline}"
                        )
            else:
                raise UsageError(f"error: --{name}: invalid option")
        elif arg.startswith("-") and arg != "-":
            cluster = arg[1:]
            pos = 0
            while pos < len(cluster):
                short = cluster[pos]
                if short in _SHORT_BOOLS:
                    _SHORT_BOOLS[short](opts)
                    pos += 1
                    continue
                if short in _SHORT_VALUES:
                    rest = cluster[pos + 1 :]
                    if rest:
                        value = rest
                    elif index + 1 < len(args):
                        index += 1
                        value = args[index]
                    else:
                        raise UsageError(f"error: -{short}: missing argument")
                    _SHORT_VALUES[short](opts, value)
                    break
                raise UsageError(f"error: -{short}: invalid option")
        else:
            raise UsageError(f"error: unexpected argument: {arg}")
        index += 1

    if opts.mode != "dmenu":
        opts.dmenu0 = False
    if opts.select is not None and opts.select_index is not None:
        raise UsageError(
            "error: --select and --select-index cannot be used together"
        )
    if opts.hide_prompt and opts.prompt_only:
        raise UsageError(
            "error: --hide-prompt and --prompt-only cannot be used together"
        )
    return opts


def help_text() -> str:
    return (
        "Usage: peel launch [OPTION]...\n"
        "Native Peel Launcher for XDG applications, PATH commands and dmenu.\n"
        "\n"
        "Modes:\n"
        "  -d, --dmenu                 read newline-separated entries from stdin\n"
        "      --dmenu0                like --dmenu, but NUL-separated input\n"
        "      --index                 print the selected entry's 0-based index\n"
        "  -R, --no-run-if-empty       exit 1 without UI when stdin is empty\n"
        "      --only-match            only accept an existing matching entry\n"
        "      --prompt-only=TEXT      show only the prompt; Enter returns text\n"
        "      --list-executables-in-path\n"
        "                              include PATH executables and allow args\n"
        "\n"
        "Input and results:\n"
        "  -p, --prompt=TEXT           prompt text\n"
        "      --placeholder=TEXT      placeholder text\n"
        "      --hide-prompt           hide the prompt label\n"
        "  -l, --lines=COUNT           maximum visible result rows (0 hides list)\n"
        "  -w, --width=CHARS           approximate window width in characters\n"
        "  -I, --no-icons              hide icons\n"
        "      --password[=CHARACTER]  hide typed input (password prompt)\n"
        "  -F, --fields=FIELDS         comma-separated fields to match\n"
        "                              (filename,name,generic,exec,categories,\n"
        "                              keywords,comment)\n"
        "      --show-actions          include desktop actions in the list\n"
        "      --select=TEXT           preselect first matching entry\n"
        "      --select-index=INDEX    preselect by input index\n"
        "      --search=TEXT           initial search query\n"
        "      --auto-select           execute when exactly one match remains\n"
        "      --with-nth, --accept-nth, --match-nth, --nth-delimiter\n"
        "                              dmenu column display/accept/match rules\n"
        "\n"
        "Appearance and launch:\n"
        "  -f, --font=FONT             font override (family:size=11)\n"
        "      --icon-theme=NAME       icon theme override\n"
        "  -o, --output=OUTPUT         monitor connector to show on\n"
        "  -T, --terminal=COMMAND      terminal command for Terminal=true apps\n"
        "      --layer=top|overlay     layer-shell layer (default: overlay)\n"
        "  -n, --namespace=NAME        layer-shell namespace\n"
        "  -a, --anchor=ANCHOR         top-left|top|top-right|left|center|right|\n"
        "                              bottom-left|bottom|bottom-right\n"
        "      --x-margin=N --y-margin=N\n"
        "      --launch-prefix=COMMAND prefix command argv\n"
        "      --config=PATH           native JSON or fuzzel-style INI config\n"
        "      --override=[section.]KEY=VALUE\n"
        "      --check-config          validate --config and exit\n"
        "  -v, --version               print the version and quit\n"
        "  -h, --help                  print this help and quit\n"
        "\n"
        "The active backend is selected in Peel Settings or settings.json "
        "(launcher.backend = \"peel\" | \"fuzzel\").\n"
    )


def _ini_value(raw: str) -> str:
    """Parse a fuzzel config value, preserving quoted whitespace."""
    stripped = raw.strip()
    if (
        len(stripped) >= 2
        and stripped[0] == stripped[-1]
        and stripped[0] in ('"', "'")
    ):
        quote = stripped[0]
        inner = stripped[1:-1]
        result: list[str] = []
        index = 0
        while index < len(inner):
            char = inner[index]
            if (
                char == "\\"
                and index + 1 < len(inner)
                and inner[index + 1] in ("\\", quote)
            ):
                result.append(inner[index + 1])
                index += 2
                continue
            result.append(char)
            index += 1
        return "".join(result)
    return stripped


def _strip_ini_comment(line: str) -> str:
    for index in range(1, len(line)):
        if line[index] == "#" and line[index - 1] in (" ", "\t"):
            return line[:index].rstrip()
    return line


def _parse_ini_file(
    path: Path, stack: set[Path] | None = None
) -> dict[str, dict[str, str]]:
    stack = set() if stack is None else stack
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    if resolved in stack:
        raise UsageError(f"error: config include cycle: {path}")
    stack.add(resolved)
    try:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise UsageError(f"error: cannot read config {path}: {exc}") from exc
        sections: dict[str, dict[str, str]] = {"main": {}}
        current = "main"
        for lineno, raw_line in enumerate(text.splitlines(), 1):
            line = _strip_ini_comment(raw_line.strip()).strip()
            if not line or line.startswith(("#", ";")):
                continue
            if line.startswith("["):
                if not line.endswith("]"):
                    raise UsageError(
                        f"error: invalid config {path}:{lineno}: malformed section"
                    )
                current = line[1:-1].strip().lower() or "main"
                sections.setdefault(current, {})
                continue
            if "=" not in line:
                raise UsageError(
                    f"error: invalid config {path}:{lineno}: "
                    "expected KEY=VALUE"
                )
            raw_key, raw_value = line.split("=", 1)
            key = raw_key.strip().lower().replace("_", "-")
            if not key:
                raise UsageError(
                    f"error: invalid config {path}:{lineno}: empty key"
                )
            if current == "main" and key == "include":
                include_text = _ini_value(raw_value)
                if not include_text or not (
                    include_text.startswith("/") or include_text.startswith("~/")
                ):
                    raise UsageError(
                        f"error: invalid config {path}:{lineno}: include path "
                        "must be absolute or start with ~/"
                    )
                include_path = Path(include_text).expanduser()
                included = _parse_ini_file(include_path, stack)
                for section, values in included.items():
                    sections.setdefault(section, {}).update(values)
                continue
            sections.setdefault(current, {})[key] = _ini_value(raw_value)
        return sections
    finally:
        stack.discard(resolved)


def _parse_ini(path: Path) -> dict[str, dict[str, str]]:
    return _parse_ini_file(path)


def _parse_json_config(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"error: cannot read config {path}: {exc}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise UsageError(f"error: invalid JSON config {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise UsageError(f"error: invalid config {path}: expected an object")
    return raw


def _looks_like_json(path: Path) -> bool:
    if path.suffix.lower() == ".json":
        return True
    try:
        return path.read_text(encoding="utf-8").lstrip().startswith("{")
    except OSError:
        return False


def _apply_ini_setting(
    name: str, value: str, config: dict, opts: LauncherOptions
) -> None:
    key = str(name).strip().lower().replace("_", "-")
    text = str(value)
    if key == "lines":
        opts.lines = _parse_int(text, "lines", 0)
    elif key == "width":
        opts.width_chars = _parse_int(text, "width", 0)
    elif key == "font":
        opts.font = text
    elif key == "icon-theme":
        opts.icon_theme = text
    elif key == "prompt":
        opts.prompt = text
    elif key == "prompt-only":
        opts.prompt = text
        opts.prompt_only = True
    elif key == "placeholder":
        opts.placeholder = text
    elif key == "hide-prompt":
        opts.hide_prompt = _parse_bool(text)
    elif key in ("icons", "icons-enabled"):
        opts.no_icons = not _parse_bool(text)
    elif key == "no-icons":
        opts.no_icons = _parse_bool(text)
    elif key == "list-executables-in-path":
        opts.list_executables = _parse_bool(text)
    elif key == "anchor":
        opts.anchor = _validate_anchor(text)
        opts.layout_explicit = True
    elif key == "x-margin":
        opts.x_margin = _parse_int(text, "x-margin")
        opts.layout_explicit = True
    elif key == "y-margin":
        opts.y_margin = _parse_int(text, "y-margin")
        opts.layout_explicit = True
    elif key == "output":
        opts.output = text
    elif key == "layer":
        opts.layer = _validate_layer(text)
    elif key == "namespace":
        opts.namespace = text
    elif key == "launch-prefix":
        opts.launch_prefix = _shlex_value(text, "launch-prefix")
    elif key == "terminal":
        opts.terminal = _shlex_value(text, "terminal")
    elif key == "dmenu":
        opts.mode = "dmenu" if _parse_bool(text) else "apps"
    elif key == "dmenu0":
        opts.dmenu0 = _parse_bool(text)
        if opts.dmenu0:
            opts.mode = "dmenu"
    elif key == "show-actions":
        _assign(opts, "show_actions", _parse_bool(text))
    elif key == "fields":
        _assign(opts, "match_fields", parse_match_fields(text))
    elif key == "only-match":
        opts.only_match = _parse_bool(text)
    elif key == "auto-select":
        opts.auto_select = _parse_bool(text)
    elif key == "minimal-lines":
        opts.minimal_lines = _parse_bool(text)
    elif key == "index":
        opts.index = _parse_bool(text)
    elif key == "no-run-if-empty":
        opts.no_run_if_empty = _parse_bool(text)
    elif key == "search":
        opts.search = text
    elif key == "select":
        opts.select = text
    elif key == "select-index":
        opts.select_index = _parse_int(text, "select-index", 0)
    elif key == "with-nth":
        opts.with_nth = text
    elif key == "accept-nth":
        opts.accept_nth = text
    elif key == "match-nth":
        opts.match_nth = text
    elif key == "nth-delimiter":
        opts.nth_delimiter = _parse_nth_delimiter(text)
    elif key == "dpi-aware":
        lowered = text.strip().lower()
        if lowered not in ("auto", "no", "yes"):
            _parse_bool(text)
    # Other fuzzel.ini keys (colors, padding, ...) are accepted and ignored.


def _apply_dmenu_setting(
    name: str, value: str, opts: LauncherOptions
) -> None:
    key = str(name).strip().lower().replace("_", "-")
    text = str(value)
    if key == "mode":
        mode = text.strip().lower()
        if mode not in ("text", "index"):
            raise UsageError(
                f"error: dmenu.mode: invalid value (text|index): {text}"
            )
        opts.index = mode == "index"
    elif key == "exit-immediately-if-empty":
        opts.no_run_if_empty = _parse_bool(text)


def _apply_ini_sections(
    sections: dict[str, dict[str, str]],
    config: dict,
    opts: LauncherOptions,
) -> None:
    for key, value in sections.get("main", {}).items():
        _apply_ini_setting(key, value, config, opts)
    for key, value in sections.get("dmenu", {}).items():
        _apply_dmenu_setting(key, value, opts)


def _apply_json_config(raw: dict, config: dict) -> None:
    for key, value in raw.items():
        normalized = str(key).strip().lower().replace("-", "_")
        if normalized in (
            "backend",
            "width",
            "lines",
            "dmenu_lines",
            "font",
            "icon_theme",
            "icon_size",
            "icon_position",
            "border_width",
            "border_radius",
            "opacity",
            "anchor",
            "x_margin",
            "y_margin",
            "monitor_positions",
            "show_actions",
            "match_fields",
        ):
            config[normalized] = value


def _apply_override(
    value: str, config: dict, opts: LauncherOptions
) -> None:
    if "=" not in value:
        raise UsageError(f"error: --override: expected KEY=VALUE: {value}")
    lhs, raw_value = value.split("=", 1)
    section, dot, key = lhs.rpartition(".")
    if not dot:
        section, key = "main", lhs
    else:
        section = section.strip().lower()
    key = key.strip()
    if not key:
        raise UsageError(f"error: --override: invalid key: {value}")
    parsed = _ini_value(raw_value)
    if section == "dmenu":
        _apply_dmenu_setting(key, parsed, opts)
    elif section == "main":
        _apply_ini_setting(key, parsed, config, opts)
    # Other fuzzel sections (colors, border, key-bindings) are accepted and
    # ignored: Peel's palette and theme own the visuals.


def resolve_launcher_options(
    base_config: dict, cli: LauncherOptions
) -> tuple[dict, LauncherOptions]:
    """Merge base JSON config, optional INI/JSON config, overrides and CLI."""
    config = copy.deepcopy(base_config)
    effective = LauncherOptions()
    json_config_has_lines = False

    if cli.config_path:
        path = Path(cli.config_path).expanduser()
        if _looks_like_json(path):
            raw_config = _parse_json_config(path)
            json_config_has_lines = "lines" in raw_config
            _apply_json_config(raw_config, config)
        else:
            _apply_ini_sections(_parse_ini(path), config, effective)
    for override in cli.overrides:
        _apply_override(override, config, effective)

    if "show_actions" not in effective.explicit and config.get("show_actions") is not None:
        effective.show_actions = _parse_bool(config.get("show_actions"))
    if "match_fields" not in effective.explicit and config.get("match_fields") is not None:
        effective.match_fields = parse_match_fields(config.get("match_fields"))

    # Explicit CLI fields win over config/override values.
    for item in fields(LauncherOptions):
        if item.name in ("explicit", "config_path", "overrides", "check_config"):
            continue
        if item.name in cli.explicit:
            setattr(effective, item.name, getattr(cli, item.name))
    effective.config_path = cli.config_path
    effective.overrides = cli.overrides
    effective.check_config = cli.check_config
    effective.show_help = cli.show_help
    effective.show_version = cli.show_version
    effective.explicit = set(cli.explicit)

    if (
        effective.mode == "dmenu"
        and effective.lines is None
        and not json_config_has_lines
    ):
        try:
            dmenu_lines = max(
                0,
                int(config.get("dmenu_lines", config.get("lines", 12))),
            )
        except (TypeError, ValueError):
            dmenu_lines = max(0, int(config.get("lines", 12)))
        config["lines"] = dmenu_lines
    if effective.lines is not None:
        config["lines"] = max(0, int(effective.lines))
    if effective.width_chars is not None:
        config["width"] = width_pixels(effective.width_chars)
    if effective.font is not None:
        config["font"] = effective.font
    if effective.icon_theme is not None:
        config["icon_theme"] = effective.icon_theme
    if effective.mode == "dmenu":
        if effective.prompt_only:
            effective.lines = 0
            config["lines"] = 0
    else:
        effective.dmenu0 = False
    if not effective.terminal and "terminal" not in cli.explicit:
        env_terminal = os.environ.get("TERMINAL", "").strip()
        if env_terminal:
            try:
                effective.terminal = (*shlex.split(env_terminal), "-e")
            except ValueError:
                effective.terminal = (env_terminal, "-e")
    if effective.select is not None and effective.select_index is not None:
        raise UsageError(
            "error: --select and --select-index cannot be used together"
        )
    if effective.hide_prompt and effective.prompt_only:
        raise UsageError(
            "error: --hide-prompt and --prompt-only cannot be used together"
        )
    return config, effective


def width_pixels(chars: int) -> int:
    """Approximate fuzzel's character-based width in logical pixels."""
    return max(300, min(1600, int(chars) * 9 + 80))


def check_config_file(
    path: Path | str, *, missing_ok: bool = False
) -> str | None:
    """Return an error message when a config file is invalid, else None."""
    config_path = Path(path).expanduser()
    if not config_path.exists():
        if missing_ok:
            return None
        return f"{config_path}: no such file"
    try:
        if _looks_like_json(config_path):
            _parse_json_config(config_path)
        else:
            sections = _parse_ini(config_path)
            _apply_ini_sections(sections, {}, LauncherOptions())
    except UsageError as exc:
        return str(exc).removeprefix("error: ")
    return None


def initial_prompt(opts: LauncherOptions) -> str:
    if opts.prompt is not None:
        return opts.prompt
    return DEFAULT_PROMPT_DMENU if opts.mode == "dmenu" else DEFAULT_PROMPT_APPS


def initial_placeholder(opts: LauncherOptions) -> str:
    if opts.placeholder is not None:
        return opts.placeholder
    return "" if opts.mode == "dmenu" else "Search applications"
