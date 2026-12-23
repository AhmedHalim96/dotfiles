"""Configured font family checks."""

from __future__ import annotations

import re
import shutil

from ..common import run_tool
from ..models import CheckResult, _check


def _configured_font_families(settings: dict) -> list[str]:
    apps = settings.get("apps") or {}
    families: list[str] = []

    def add(value: object) -> None:
        if not isinstance(value, str):
            return
        family = value.strip()
        if family and family not in families:
            families.append(family)

    kitty = apps.get("kitty") or {}
    add(kitty.get("font_family"))

    fuzzel_font = (apps.get("fuzzel") or {}).get("font")
    if isinstance(fuzzel_font, str):
        for piece in fuzzel_font.split(","):
            add(piece.split(":", 1)[0].strip())

    gtk_font = (apps.get("gtk") or {}).get("font")
    if isinstance(gtk_font, str):
        family = re.sub(r"\s+\d+(?:\.\d+)?\s*$", "", gtk_font.strip())
        add(family)
    return families

def _fonts_check(settings: dict) -> CheckResult:
    families = _configured_font_families(settings)
    if not families:
        return _check(
            "fonts.configured",
            "fonts",
            "Configured fonts",
            "No font families are configured",
        )
    fc_match = shutil.which("fc-match")
    if not fc_match:
        return _check(
            "fonts.configured",
            "fonts",
            "Configured fonts",
            "fc-match was not found on PATH",
            "unknown",
            detail="Install fontconfig to verify configured font families.",
        )
    fallbacks: list[str] = []
    for family in families:
        result = run_tool(
            [fc_match, "-f", "%{family}\n", family], timeout=5
        )
        if result is None or result.returncode != 0 or not result.stdout.strip():
            fallbacks.append(f"{family}: fc-match failed")
            continue
        matched = result.stdout.strip().splitlines()[0].strip()
        if family.casefold() not in matched.casefold():
            fallbacks.append(f"{family} → {matched}")
    if fallbacks:
        return _check(
            "fonts.configured",
            "fonts",
            "Configured fonts",
            f"{len(fallbacks)} configured font(s) fall back",
            "warn",
            detail="\n".join(fallbacks),
        )
    return _check(
        "fonts.configured",
        "fonts",
        "Configured fonts",
        "All configured font families resolve",
        detail=", ".join(families),
    )
