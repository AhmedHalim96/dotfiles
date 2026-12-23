"""Package manifests, distro mapping and install-plan resolution."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .runner import CommandRunner

DATA_DIR = Path(__file__).resolve().parent / "data"


def load_package_data(data_dir: Path | None = None) -> dict[str, Any]:
    """Load ``meta.json`` and one package file per supported family."""
    directory = Path(data_dir) if data_dir is not None else DATA_DIR
    meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
    families = {}
    for family in meta.get("families") or ():
        path = directory / f"{family}.json"
        families[family] = json.loads(path.read_text(encoding="utf-8"))
    return {
        "dotfiles": dict(meta.get("dotfiles") or {}),
        "families": families,
    }


PACKAGE_DATA: dict[str, Any] = load_package_data()


def unique(items: list[str] | tuple[str, ...]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        value = str(item).strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]
    return []


def read_package_manifest(path: Path) -> list[str]:
    if not path.is_file():
        return []
    packages: list[str] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            packages.append(line)
    return unique(packages)


def family_config(
    family: str, data: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    families = (data or PACKAGE_DATA)["families"]
    if family not in families:
        raise KeyError(f"Unsupported package family: {family}")
    return dict(families[family])


@dataclass
class PackagePlan:
    family: str
    manager: str
    core: list[str]
    native: list[str]
    foreign: list[str] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)
    source: str = "core"
    missing_manifest: str | None = None

    @property
    def native_count(self) -> int:
        return len(self.native)

    @property
    def foreign_count(self) -> int:
        return len(self.foreign)


def resolve_package_plan(
    family: str,
    source_dir: Path | None,
    *,
    core_only: bool = False,
    skip_foreign: bool = False,
    data: Mapping[str, Any] | None = None,
) -> PackagePlan:
    cfg = family_config(family, data)
    manager = str(cfg.get("package_manager") or family)
    core = unique(_as_list(cfg.get("base")) + _as_list(cfg.get("core")))

    if family == "arch":
        foreign_core = [] if skip_foreign else _as_list(cfg.get("foreign_core"))
        if core_only:
            return PackagePlan(
                family=family,
                manager=manager,
                core=core,
                native=core,
                foreign=unique(foreign_core),
                source="core",
            )
        native_rel = cfg.get("native_manifest") or ".repo/packages/native.txt"
        foreign_rel = cfg.get("foreign_manifest") or ".repo/packages/foreign.txt"
        native_manifest = source_dir / native_rel if source_dir else None
        foreign_manifest = source_dir / foreign_rel if source_dir else None
        native_items = (
            read_package_manifest(native_manifest)
            if native_manifest is not None
            else []
        )
        foreign_items = (
            read_package_manifest(foreign_manifest)
            if foreign_manifest is not None
            else []
        )
        skip = set(_as_list(cfg.get("skip_foreign")))
        foreign = (
            []
            if skip_foreign
            else unique(
                [pkg for pkg in foreign_core + foreign_items if pkg not in skip]
            )
        )
        missing = None
        if native_manifest is not None and not native_manifest.is_file():
            missing = native_rel
        source = (
            "manifest"
            if (native_items or foreign_items)
            else ("core+missing" if missing else "core")
        )
        return PackagePlan(
            family=family,
            manager=manager,
            core=core,
            native=unique(core + native_items),
            foreign=foreign,
            source=source,
            missing_manifest=missing,
        )

    if core_only:
        return PackagePlan(
            family=family,
            manager=manager,
            core=core,
            native=core,
            source="core",
        )

    manifest_rel = cfg.get("manifest")
    if manifest_rel and source_dir:
        manifest = source_dir / manifest_rel
        if manifest.is_file():
            items = read_package_manifest(manifest)
            return PackagePlan(
                family=family,
                manager=manager,
                core=core,
                native=unique(core + items),
                source=f"manifest:{manifest_rel}",
            )

    arch_cfg = family_config("arch", data)
    arch_native_rel = (
        arch_cfg.get("native_manifest") or ".repo/packages/native.txt"
    )
    arch_foreign_rel = (
        arch_cfg.get("foreign_manifest") or ".repo/packages/foreign.txt"
    )
    arch_native = (
        read_package_manifest(source_dir / arch_native_rel)
        if source_dir
        else []
    )
    arch_foreign = (
        read_package_manifest(source_dir / arch_foreign_rel)
        if source_dir
        else []
    )
    if not arch_native and not arch_foreign:
        return PackagePlan(
            family=family,
            manager=manager,
            core=core,
            native=core,
            source="core",
            missing_manifest=manifest_rel,
        )

    from_arch = cfg.get("from_arch") or {}
    mapped: list[str] = []
    unmapped: list[str] = []
    for package in unique(arch_native + arch_foreign):
        target = from_arch.get(package)
        if target:
            mapped.extend(_as_list(target))
        else:
            unmapped.append(package)
    manual_names = set(_as_list(cfg.get("manual")))
    manual = [package for package in unmapped if package in manual_names]
    return PackagePlan(
        family=family,
        manager=manager,
        core=core,
        native=unique(core + mapped),
        foreign=[],
        unmapped=unmapped,
        manual=manual,
        source="arch-mapping",
    )


def package_install_hint(
    family: str, arch_packages: list[str] | tuple[str, ...]
) -> tuple[str, str]:
    """Return ``(command, label)`` for installing Arch-named packages on a distro."""
    names = unique(list(arch_packages))
    if family == "arch":
        return (
            "sudo pacman -S --needed " + " ".join(names),
            "Install with pacman",
        )
    cfg = family_config(family)
    mapping = cfg.get("from_arch") or {}
    mapped: list[str] = []
    for package in names:
        target = mapping.get(package)
        if target:
            mapped.extend(_as_list(target))
        else:
            mapped.append(package)
    mapped = unique(mapped)
    if family == "fedora":
        return ("sudo dnf install " + " ".join(mapped), "Install with dnf")
    if family == "debian":
        return ("sudo apt install " + " ".join(mapped), "Install with apt")
    return ("sudo pacman -S --needed " + " ".join(names), "Install with pacman")


def absent_base_tools(
    runner: CommandRunner, base_packages: list[str]
) -> list[str]:
    """Return base packages whose command is not on PATH."""
    tool_for = {
        "git": "git",
        "age": "age",
        "chezmoi": "chezmoi",
    }
    missing: list[str] = []
    for package in base_packages:
        tool = tool_for.get(package, package)
        if not runner.which(tool):
            missing.append(package)
    return unique(missing)


__all__ = [
    "DATA_DIR",
    "PACKAGE_DATA",
    "PackagePlan",
    "absent_base_tools",
    "family_config",
    "load_package_data",
    "package_install_hint",
    "read_package_manifest",
    "resolve_package_plan",
    "unique",
]
