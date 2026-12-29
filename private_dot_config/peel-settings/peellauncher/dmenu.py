"""dmenu compatibility helpers for Peel Launcher (stdlib-only)."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass

from . import apps
from .options import LauncherOptions


@dataclass(frozen=True)
class DmenuEntry:
    index: int
    raw: str
    display: str
    match_text: str
    accept_text: str
    icon: str = ""


def format_nth(
    value: str, spec: str | None, delimiter: str = "\t"
) -> str:
    """Format one dmenu input line using fuzzel's --*-nth rules."""
    if spec is None:
        return value
    text = str(spec)
    digits = re.match(r"\s*([0-9]+)", text)
    if digits is not None:
        number = int(digits.group(1), 10)
        if number == 0:
            return value
        text = f"{{{number}}}"
    elif text == "":
        return value

    columns = value.split(delimiter) if delimiter else [value]
    col_count = len(columns)
    result: list[str] = []
    copy_start = 0
    search_from = 0
    while True:
        arg_start = text.find("{", search_from)
        if arg_start == -1:
            result.append(text[copy_start:])
            break
        arg_end = text.find("}", arg_start + 1)
        if arg_end == -1:
            search_from = arg_start + 1
            continue
        body = text[arg_start + 1 : arg_end]
        match = re.fullmatch(r"([0-9]+)(\.\.([0-9]*))?", body)
        valid = match is not None
        start = end = 0
        is_range = False
        if match is not None:
            start = int(match.group(1), 10)
            is_range = match.group(2) is not None
            if is_range:
                end_text = match.group(3) or ""
                end = int(end_text, 10) if end_text else 0
                if end == 0:
                    end = col_count
            else:
                end = start
            valid = (
                1 <= start <= col_count
                and start <= end <= col_count
            )
        if not valid:
            search_from = arg_start + 1
            continue
        result.append(text[copy_start:arg_start])
        if is_range:
            # Fuzzel separates expanded range columns with a single space,
            # regardless of --nth-delimiter.
            result.append(" ".join(columns[start - 1 : end]))
        else:
            result.append(columns[start - 1])
        copy_start = arg_end + 1
        search_from = copy_start
    return "".join(result)


def accepted_output(
    entry: DmenuEntry | None,
    input_text: str,
    opts: LauncherOptions,
) -> str:
    """Compute fuzzel's stdout value for a selected entry or custom input."""
    if opts.index:
        return str(entry.index) if entry is not None else "-1"
    source = entry.raw if entry is not None else input_text
    return format_nth(source, opts.accept_nth, opts.nth_delimiter)


def _icon_from_metadata(metadata: str) -> str:
    for field in metadata.split("\x00"):
        if field.startswith("icon\x1f"):
            return field.split("\x1f", 1)[1].strip()
    return ""


def _split_line_metadata(line: str) -> tuple[str, str]:
    """Strip rofi-style NUL metadata and extract its icon, if any."""
    if "\x00" not in line:
        return line, ""
    raw, metadata = line.split("\x00", 1)
    return raw, _icon_from_metadata(metadata)


def _split_chunks(data: bytes | str, delimiter: bytes | str) -> list:
    chunks = data.split(delimiter)
    if chunks and chunks[-1] == (b"" if isinstance(delimiter, bytes) else ""):
        chunks.pop()
    return chunks


def _decode_chunk(
    chunk: bytes | str, nul: bool
) -> tuple[str, str] | None:
    if isinstance(chunk, str):
        if nul:
            return chunk, ""
        return _split_line_metadata(chunk)
    if nul:
        try:
            return chunk.decode("utf-8"), ""
        except UnicodeDecodeError:
            return None
    raw_bytes, separator, metadata_bytes = chunk.partition(b"\0")
    try:
        raw = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not separator:
        return raw, ""
    metadata = metadata_bytes.decode("utf-8", "replace")
    return raw, _icon_from_metadata(metadata)


def parse_input(
    data: bytes | str,
    *,
    nul: bool = False,
    with_nth: str | None = None,
    accept_nth: str | None = None,
    match_nth: str | None = None,
    nth_delimiter: str = "\t",
) -> list[DmenuEntry]:
    if not data:
        return []
    if isinstance(data, (bytes, bytearray)):
        chunks = _split_chunks(bytes(data), b"\0" if nul else b"\n")
    else:
        chunks = _split_chunks(str(data), "\0" if nul else "\n")

    entries: list[DmenuEntry] = []
    # Every delimiter chunk occupies an ordinal position, matching fuzzel's
    # original input index even when a chunk is dropped for invalid UTF-8.
    for index, chunk in enumerate(chunks):
        decoded = _decode_chunk(chunk, nul)
        if decoded is None:
            continue
        raw, icon = decoded
        display = format_nth(raw, with_nth, nth_delimiter)
        match_source = match_nth if match_nth is not None else with_nth
        match_text = format_nth(raw, match_source, nth_delimiter)
        accept_text = format_nth(raw, accept_nth, nth_delimiter)
        entries.append(
            DmenuEntry(
                index=index,
                raw=raw,
                display=display,
                match_text=match_text,
                accept_text=accept_text,
                icon=icon,
            )
        )
    return entries


def entries_from_options(
    data: bytes | str, opts: LauncherOptions
) -> list[DmenuEntry]:
    return parse_input(
        data,
        nul=opts.dmenu0,
        with_nth=opts.with_nth,
        accept_nth=opts.accept_nth,
        match_nth=opts.match_nth,
        nth_delimiter=opts.nth_delimiter,
    )


def read_stdin_entries(
    opts: LauncherOptions, stream=None
) -> list[DmenuEntry]:
    if opts.mode != "dmenu" or opts.prompt_only:
        return []
    handle = stream if stream is not None else sys.stdin.buffer
    data = handle.read()
    return entries_from_options(data, opts)


def rank_entries(
    entries: list[DmenuEntry], query: str
) -> list[DmenuEntry]:
    tokens = apps._query_tokens(query)
    if not tokens:
        return sorted(entries, key=lambda entry: entry.index)
    scored: list[tuple[float, int, DmenuEntry]] = []
    for entry in entries:
        score = apps.score_text_tokens(tokens, entry.match_text)
        if score is None or score <= 0:
            continue
        scored.append((score, entry.index, entry))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored]


def find_select(
    entries: list[DmenuEntry], needle: str
) -> DmenuEntry | None:
    lowered = needle.strip().lower()
    if not lowered:
        return entries[0] if entries else None
    for entry in entries:
        haystacks = (
            entry.display.lower(),
            entry.raw.lower(),
            entry.match_text.lower(),
        )
        if any(lowered in haystack for haystack in haystacks):
            return entry
    ranked = rank_entries(entries, needle)
    return ranked[0] if ranked else None
