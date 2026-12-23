"""Tests for bootstrap distro detection, package planning and install hints."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from peel.bootstrap import (
    UnsupportedDistro,
    detect_distro,
    distro_for_family,
    family_for,
    package_install_hint,
    parse_os_release,
    resolve_distro,
    resolve_package_plan,
)
from peelgen import health
from tests.bootstrap_support import _write_os_release, _write_package_manifests


class DistroDetectionTests(unittest.TestCase):
    def test_parse_os_release_handles_quotes_and_escapes(self) -> None:
        values = parse_os_release(
            '# comment\nID=arch\nNAME="Arch Linux"\n'
            'PRETTY_NAME="Arch \\"Linux\\""\nEMPTY=\n'
            "ID_LIKE='arch linux'\nBROKEN LINE\n"
        )
        self.assertEqual(values["ID"], "arch")
        self.assertEqual(values["NAME"], "Arch Linux")
        self.assertEqual(values["PRETTY_NAME"], 'Arch "Linux"')
        self.assertEqual(values["ID_LIKE"], "arch linux")
        self.assertEqual(values["EMPTY"], "")
        self.assertNotIn("BROKEN LINE", values)

    def test_family_for_recognizes_derivatives(self) -> None:
        self.assertEqual(family_for({"ID": "arch"}), "arch")
        self.assertEqual(family_for({"ID": "nobara", "ID_LIKE": "fedora"}), "fedora")
        self.assertEqual(family_for({"ID": "ubuntu", "ID_LIKE": "debian"}), "debian")
        self.assertEqual(
            family_for({"ID": "endeavouros", "ID_LIKE": "arch"}), "arch"
        )
        self.assertIsNone(family_for({"ID": "gentoo"}))

    def test_detect_distro_from_file_and_unsupported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fedora = _write_os_release(root / "fedora", "fedora", "Fedora Linux")
            distro = detect_distro(fedora)
            self.assertEqual(distro.family, "fedora")
            self.assertEqual(distro.pretty_name, "Fedora Linux")

            gentoo = _write_os_release(root / "gentoo", "gentoo", "Gentoo")
            with self.assertRaises(UnsupportedDistro) as caught:
                detect_distro(gentoo)
            self.assertIn("Arch, Fedora and Debian", str(caught.exception))

    def test_resolve_distro_override(self) -> None:
        missing = Path("/nonexistent/os-release")
        self.assertEqual(
            resolve_distro("debian", path=missing).family, "debian"
        )
        with self.assertRaises(UnsupportedDistro):
            resolve_distro("gentoo", path=missing)


class PackagePlanTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.source = Path(self._tmp.name) / "dotfiles"
        self.source.mkdir()
        _write_package_manifests(self.source)

    def test_arch_manifest_plan_dedupes_and_skips_yay_bin(self) -> None:
        plan = resolve_package_plan("arch", self.source)
        self.assertEqual(plan.manager, "pacman")
        self.assertEqual(plan.source, "manifest")
        self.assertIn("neovim", plan.native)
        self.assertIn("python-gobject", plan.native)
        self.assertIn("eww", plan.native)
        self.assertEqual(len(plan.native), len(set(plan.native)))
        self.assertIn("mangowm", plan.foreign)
        self.assertIn("eww", plan.foreign)
        self.assertIn("sddm-astronaut-theme", plan.foreign)
        self.assertNotIn("yay-bin", plan.foreign)
        self.assertEqual(plan.unmapped, [])

    def test_arch_core_only_and_skip_foreign(self) -> None:
        plan = resolve_package_plan("arch", self.source, core_only=True)
        self.assertEqual(plan.native, plan.core)
        self.assertIn("eww", plan.foreign)
        self.assertIn("sddm-astronaut-theme", plan.foreign)
        self.assertNotIn("mangowm", plan.foreign)
        skipped = resolve_package_plan("arch", self.source, skip_foreign=True)
        self.assertEqual(skipped.foreign, [])

    def test_fedora_and_debian_fall_back_to_arch_mapping(self) -> None:
        fedora = resolve_package_plan("fedora", self.source)
        self.assertEqual(fedora.manager, "dnf")
        self.assertEqual(fedora.source, "arch-mapping")
        self.assertIn("neovim", fedora.native)
        self.assertIn("gh", fedora.native)
        self.assertIn("python3-gobject", fedora.native)
        self.assertIn("wl-clipboard", fedora.native)
        self.assertIn("eww", fedora.unmapped)
        self.assertIn("mangowm", fedora.unmapped)
        self.assertIn("sddm-astronaut-theme", fedora.unmapped)
        self.assertIn("mangowm", fedora.manual)
        self.assertNotIn("neovim", fedora.unmapped)

        debian = resolve_package_plan("debian", self.source)
        self.assertEqual(debian.manager, "apt")
        self.assertIn("gh", debian.native)
        self.assertIn("python3-gi", debian.native)
        self.assertIn("libgtk-4-1", debian.native)
        self.assertIn("eww", debian.unmapped)
        self.assertIn("mangowm", debian.unmapped)

    def test_native_manifest_override_is_preferred(self) -> None:
        packages = self.source / ".repo/packages"
        (packages / "fedora.txt").write_text("# comment\nkitty\nneovim\nkitty\n")
        plan = resolve_package_plan("fedora", self.source)
        self.assertEqual(plan.source, "manifest:.repo/packages/fedora.txt")
        self.assertIn("kitty", plan.native)
        self.assertEqual(plan.unmapped, [])

    def test_missing_manifests_use_core_set(self) -> None:
        empty = Path(self._tmp.name) / "empty"
        empty.mkdir()
        plan = resolve_package_plan("arch", empty)
        self.assertEqual(plan.native, plan.core)
        self.assertEqual(plan.missing_manifest, ".repo/packages/native.txt")
        no_source = resolve_package_plan("arch", None)
        self.assertEqual(no_source.native, no_source.core)
        self.assertIsNone(no_source.missing_manifest)

    def test_install_hint_maps_arch_names(self) -> None:
        command, label = package_install_hint(
            "arch", ["wl-clipboard", "wf-recorder"]
        )
        self.assertEqual(
            command, "sudo pacman -S --needed wl-clipboard wf-recorder"
        )
        self.assertEqual(label, "Install with pacman")

        command, label = package_install_hint(
            "fedora", ["wl-clipboard", "wf-recorder"]
        )
        self.assertEqual(
            command, "sudo dnf install wl-clipboard wf-recorder"
        )
        self.assertEqual(label, "Install with dnf")

        command, label = package_install_hint(
            "debian", ["python-gobject", "bluez-utils"]
        )
        self.assertEqual(command, "sudo apt install python3-gi bluez")
        self.assertEqual(label, "Install with apt")

    def test_health_package_hint_follows_distro(self) -> None:
        distro = distro_for_family("debian")
        with mock.patch(
            "peel.bootstrap.distro.detect_distro", return_value=distro
        ):
            command, label = health._package_install_hint(
                ["wl-clipboard", "wf-recorder"]
            )
        self.assertEqual(command, "sudo apt install wl-clipboard wf-recorder")
        self.assertEqual(label, "Install with apt")


if __name__ == "__main__":
    unittest.main()
