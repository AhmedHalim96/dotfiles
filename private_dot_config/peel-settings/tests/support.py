"""Shared isolated fixture for Peel health/doctor tests."""

from __future__ import annotations

import json
import os
import socket
import stat
import sys
import sysconfig
import textwrap
from pathlib import Path
from unittest import mock

from peelgen import assets, bar_runtime, health
from peelgen import outputs as outputs_mod
from peelgen.schema import DEFAULTS, sanitize


def minimal_settings() -> dict:
    """Settings with optional integrations disabled to keep fixtures light."""
    settings = sanitize(json.loads(json.dumps(DEFAULTS)))
    settings["dock"]["enabled"] = False
    settings["wallpaper"]["auto_sync"] = False
    for app in settings["apps"].values():
        if isinstance(app, dict) and "enabled" in app:
            app["enabled"] = False
    settings["apps"]["gtk"]["generate"] = False
    return settings


def current_user() -> str:
    import pwd

    return pwd.getpwuid(os.getuid()).pw_name


class PeelTestEnv:
    """Temporary home/checkout/tool directory with health constants patched."""

    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.bin = root / "bin"
        self.repo = root / "repo"
        self.runtime_dir = root / "run"
        self.cache_dir = root / "cache/peel-settings"
        self.log_dir = root / "logs"
        self.settings_path = root / "settings.json"
        self.helper_path = root / "usr/local/lib/peel-settings/peel-system-sync"
        self.system_unit_dir = root / "etc/systemd/system"
        self.status_file = root / "var/lib/peel-settings/system-sync.json"
        self.variety_marker = (
            self.home / ".config/variety/wallpaper/wallpaper.jpg.txt"
        )
        self.variety_image = (
            self.home / ".config/variety/wallpaper/wallpaper.jpg"
        )
        self.systemctl_state_path = self.log_dir / "systemctl-state.json"
        self.systemctl_log_path = self.log_dir / "systemctl.log"
        self.chezmoi_log_path = self.log_dir / "chezmoi.log"
        self.chezmoi_sync_log_path = self.log_dir / "chezmoi-sync.log"
        self.gtk_ready_path = self.cache_dir / "peel-bar/ready"
        self.socket: socket.socket | None = None
        self._patchers: list[mock._patch] = []
        self._env_patch: mock._patch | None = None
        self.real_validate_generated_errors = health._validate_generated_errors
        self.validation_mock: mock.Mock | None = None
        self._tools_installed = False

    # ---- lifecycle -----------------------------------------------------

    def start(self, testcase, settings: dict | None = None) -> "PeelTestEnv":
        for path in (
            self.home,
            self.bin,
            self.repo / "completions",
            self.repo / "system",
            self.runtime_dir,
            self.cache_dir,
            self.log_dir,
            self.system_unit_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
        testcase.addCleanup(self.stop)

        self._patch(health, "REPO_DIR", self.repo)
        self._patch(health, "DEFAULT_SETTINGS_PATH", self.settings_path)
        self._patch(health, "HELPER_PATH", self.helper_path)
        self._patch(health, "SYSTEM_UNIT_DIR", self.system_unit_dir)
        self._patch(
            health,
            "SYSTEM_SYNC_PATH_UNIT",
            self.system_unit_dir / "peel-system-sync.path",
        )
        self._patch(
            health,
            "SYSTEM_SYNC_SERVICE_UNIT",
            self.system_unit_dir / "peel-system-sync.service",
        )
        self._patch(health, "SYSTEM_STATUS_FILE", self.status_file)
        self._patch(assets, "VARIETY_WALLPAPER", self.variety_marker)
        self._patch(assets, "VARIETY_FALLBACK", self.variety_image)
        self._patch(outputs_mod, "CACHE_DIR", self.cache_dir)
        self._patch(outputs_mod, "BACKUP_DIR", self.cache_dir / "backup")
        self._patch(bar_runtime, "READY_FILE", self.gtk_ready_path)

        self.validation_mock = mock.Mock(return_value=([], None))
        self._patch(health, "_validate_generated_errors", self.validation_mock)

        environment = {
            "PATH": str(self.bin),
            "HOME": str(self.home),
            "ZDOTDIR": str(self.home / ".config/zsh"),
            "XDG_RUNTIME_DIR": str(self.runtime_dir),
            "WAYLAND_DISPLAY": "wayland-0",
            "PEEL_UI_PYTHON": str(self.bin / "peel-python"),
            "FAKE_SYSTEMCTL_STATE": str(self.systemctl_state_path),
            "FAKE_SYSTEMCTL_LOG": str(self.systemctl_log_path),
            "FAKE_CHEZMOI_STATUS": "",
            "FAKE_CHEZMOI_LOG": str(self.chezmoi_log_path),
            "FAKE_CHEZMOI_SYNC_LOG": str(self.chezmoi_sync_log_path),
            "FAKE_GTK_BAR_READY": str(self.gtk_ready_path),
        }
        self._env_patch = mock.patch.dict(os.environ, environment, clear=False)
        self._env_patch.start()

        (self.repo / "completions/_peel").write_text(
            "#compdef peel\n", encoding="utf-8"
        )
        self.write_repo_helper_source()
        self.install_tools()
        self.write_systemctl_state(self.default_systemctl_state())
        self.write_settings(settings or minimal_settings())
        return self

    def stop(self) -> None:
        if self._env_patch is not None:
            self._env_patch.stop()
            self._env_patch = None
        for patcher in reversed(self._patchers):
            patcher.stop()
        self._patchers.clear()
        if self.socket is not None:
            try:
                self.socket.close()
            except OSError:
                pass
            self.socket = None

    def _patch(self, target, attribute: str, value) -> None:
        patcher = mock.patch.object(target, attribute, value)
        patcher.start()
        self._patchers.append(patcher)

    # ---- files/state ---------------------------------------------------

    def write_settings(self, settings: dict) -> None:
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        self.settings_path.write_text(
            json.dumps(settings, indent=2) + "\n", encoding="utf-8"
        )

    def load_settings(self) -> dict:
        return sanitize(
            json.loads(self.settings_path.read_text(encoding="utf-8"))
        )

    def target_dirs(self):
        dirs = health._dirs_for_home(self.home)
        from peelgen.schema import resolve_floorp

        resolve_floorp(dirs, self.load_settings())
        return dirs

    def write_repo_helper_source(
        self, user: str | None = None, home: str | None = None
    ) -> None:
        user = current_user() if user is None else user
        home = str(self.home) if home is None else home
        source = textwrap.dedent(
            f'''\
            #!/usr/bin/env python3
            """Test stand-in for the root sync helper."""

            from pathlib import Path

            TARGET_USER = {user!r}
            TARGET_HOME = Path({home!r})
            '''
        )
        path = self.repo / "system/peel-system-sync.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")

    def install_helper(
        self, user: str | None = None, home: str | None = None
    ) -> None:
        if user is not None or home is not None:
            self.write_repo_helper_source(user, home)
        source = (self.repo / "system/peel-system-sync.py").read_text(
            encoding="utf-8"
        )
        self.helper_path.parent.mkdir(parents=True, exist_ok=True)
        self.helper_path.write_text(source, encoding="utf-8")
        self.helper_path.chmod(0o755)
        for name in ("peel-system-sync.path", "peel-system-sync.service"):
            path = self.system_unit_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("[Unit]\n", encoding="utf-8")

    def write_unit_files(self) -> None:
        unit_dir = self.home / ".config/systemd/user"
        unit_dir.mkdir(parents=True, exist_ok=True)
        for name in (
            "eww-bar.service",
            "peel-dock.service",
            "peel-lock.service",
            "peel-wallpaper.path",
            "peel-wallpaper.service",
        ):
            (unit_dir / name).write_text("[Unit]\n", encoding="utf-8")
        for name in (
            "peel-bar.service",
            "peel-notify.service",
            "peel-notify-ui.service",
            "peel-launcher.service",
        ):
            unit = unit_dir / name
            if not unit.exists():
                unit.write_text("[Unit]\n", encoding="utf-8")

    def write_sync_status(
        self, revision: int | None, errors: list[str] | None = None
    ) -> None:
        payload = {"errors": list(errors or [])}
        if revision is not None:
            payload["revision"] = revision
        self.status_file.parent.mkdir(parents=True, exist_ok=True)
        self.status_file.write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )

    def manifest_revision(self) -> int:
        manifest = self.home / ".local/share/peel-settings/system/manifest.json"
        return int(json.loads(manifest.read_text(encoding="utf-8"))["revision"])

    def install_desktop_base(self) -> None:
        completions = self.home / ".config/zsh/completions"
        completions.mkdir(parents=True, exist_ok=True)
        link = completions / "_peel"
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to(self.repo / "completions/_peel")

        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        socket_path = self.runtime_dir / "wayland-0"
        if socket_path.exists():
            socket_path.unlink()
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.bind(str(socket_path))

        key = self.home / ".config/chezmoi/key.txt"
        key.parent.mkdir(parents=True, exist_ok=True)
        key.write_text("AGE-SECRET-KEY-TEST\n", encoding="utf-8")
        key.chmod(0o600)

        (self.home / ".local/share/chezmoi").mkdir(
            parents=True, exist_ok=True
        )

    def default_systemctl_state(self) -> dict:
        unit = {
            "LoadState": "loaded",
            "ActiveState": "active",
            "SubState": "running",
            "UnitFileState": "enabled",
        }
        return {
            "manager": "running",
            "failed": [],
            "units": {
                "eww-bar.service": dict(unit),
                "peel-bar.service": {
                    "LoadState": "loaded",
                    "ActiveState": "inactive",
                    "SubState": "dead",
                    "UnitFileState": "disabled",
                },
                "peel-dock.service": dict(unit),
                "peel-lock.service": dict(unit),
                "peel-notify.service": dict(unit),
                "peel-notify-ui.service": dict(unit),
                "peel-launcher.service": dict(unit),
                "swaync.service": {
                    "LoadState": "masked",
                    "ActiveState": "inactive",
                    "SubState": "dead",
                    "UnitFileState": "masked",
                },
                "peel-wallpaper.path": {
                    **unit,
                    "SubState": "waiting",
                },
            },
        }

    def write_systemctl_state(self, state: dict) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.systemctl_state_path.write_text(
            json.dumps(state, indent=2), encoding="utf-8"
        )

    def systemctl_state(self) -> dict:
        return json.loads(
            self.systemctl_state_path.read_text(encoding="utf-8")
        )

    def systemctl_log(self) -> list[str]:
        if not self.systemctl_log_path.exists():
            return []
        return self.systemctl_log_path.read_text(encoding="utf-8").splitlines()

    def chezmoi_log(self) -> list[str]:
        if not self.chezmoi_log_path.exists():
            return []
        return self.chezmoi_log_path.read_text(encoding="utf-8").splitlines()

    def chezmoi_sync_log(self) -> list[str]:
        if not self.chezmoi_sync_log_path.exists():
            return []
        return self.chezmoi_sync_log_path.read_text(
            encoding="utf-8"
        ).splitlines()

    def make_healthy(self, settings: dict | None = None):
        """Generate outputs and install all healthy fixture pieces."""
        if settings is not None:
            self.write_settings(settings)
        create = health.apply_fix(
            "fix_create_dirs", self.settings_path, home=self.home
        )
        if not create.ok:
            raise AssertionError(create.message)
        regenerate = health.apply_fix(
            "fix_regenerate", self.settings_path, home=self.home
        )
        if not regenerate.ok:
            raise AssertionError(regenerate.message)
        self.install_desktop_base()
        self.install_helper()
        self.write_unit_files()
        self.write_systemctl_state(self.default_systemctl_state())
        self.write_sync_status(self.manifest_revision())
        return self.target_dirs()

    # ---- fake tools ----------------------------------------------------

    def install_tools(self) -> None:
        python = sys.executable
        self._script(
            "peel-python",
            f"""
            import sys
            if "-c" in sys.argv:
                print("ok")
            sys.exit(0)
            """,
            python=python,
        )
        self._script("eww", "import sys; sys.exit(0)\n")
        self._script("swaync", "import sys; sys.exit(0)\n")
        self._script("swaync-client", "import sys; sys.exit(0)\n")
        self._script("matugen", "import sys; sys.exit(0)\n")
        self._script("mmsg", "import sys; print('focused')\n")
        self._script("slurp", "import sys; sys.exit(0)\n")
        self._script("wl-copy", "import sys; sys.exit(0)\n")
        self._script(
            "wf-recorder",
            """
            import sys
            if "-L" in sys.argv:
                print("1. Name: eDP-1")
                print("2. Name: HDMI-A-1")
            sys.exit(0)
            """,
        )
        self._script(
            "fc-match",
            """
            import os, sys
            family = sys.argv[-1] if sys.argv else ""
            fallback = os.environ.get("FAKE_FC_FALLBACK", "")
            print(fallback or family)
            sys.exit(0)
            """,
        )
        self._script(
            "chezmoi",
            """
            import os, sys
            args = sys.argv[1:]
            log = os.environ.get("FAKE_CHEZMOI_LOG", "")
            if log:
                with open(log, "a", encoding="utf-8") as handle:
                    handle.write(" ".join(args) + "\\n")
            if args and args[0] == "update":
                output = os.environ.get("FAKE_CHEZMOI_UPDATE_OUTPUT", "")
                if output:
                    print(output, end="" if output.endswith("\\n") else "\\n")
                error = os.environ.get("FAKE_CHEZMOI_UPDATE_ERROR", "")
                if error:
                    print(error, end="" if error.endswith("\\n") else "\\n", file=sys.stderr)
                sys.exit(int(os.environ.get("FAKE_CHEZMOI_UPDATE_RC", "0")))
            status = os.environ.get("FAKE_CHEZMOI_STATUS", "")
            if status:
                print(status, end="" if status.endswith("\\n") else "\\n")
            sys.exit(int(os.environ.get("FAKE_CHEZMOI_RC", "0")))
            """,
        )
        self._script("git", "import sys; print('abc1234')\n")
        self._script(
            "systemctl",
            """
            import json, os, sys
            from pathlib import Path

            state_path = Path(os.environ["FAKE_SYSTEMCTL_STATE"])
            log_path = Path(os.environ["FAKE_SYSTEMCTL_LOG"])
            args = sys.argv[1:]
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(" ".join(args) + "\\n")

            def load():
                return json.loads(state_path.read_text(encoding="utf-8"))

            def save(data):
                state_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

            if args[:2] == ["--user", "is-system-running"]:
                manager = load().get("manager", "running")
                print(manager)
                sys.exit(0 if manager == "running" else 1)

            if args[:2] == ["--user", "--failed"]:
                for name in load().get("failed", []):
                    print(name)
                sys.exit(0)

            if args[:2] == ["--user", "show"]:
                unit = args[-1]
                data = load()
                units = data.get("units", {})
                if unit not in units:
                    print(f"Unit {unit} could not be found.", file=sys.stderr)
                    sys.exit(1)
                state = units[unit]
                keys = []
                index = 2
                while index < len(args) - 1:
                    if args[index] == "-p":
                        keys.append(args[index + 1])
                        index += 2
                    else:
                        index += 1
                for key in keys:
                    print(f"{key}={state.get(key, '')}")
                sys.exit(0)

            if args[:2] in (["--user", "daemon-reload"], ["--user", "reset-failed"]):
                sys.exit(0)

            if args and args[0] == "--user" and len(args) >= 3:
                action, unit = args[1], args[2]
                if action in (
                    "enable",
                    "disable",
                    "start",
                    "stop",
                    "restart",
                    "mask",
                    "unmask",
                ):
                    data = load()
                    units = data.get("units", {})
                    if unit not in units:
                        print(f"Unit {unit} could not be found.", file=sys.stderr)
                        sys.exit(1)
                    state = units[unit]
                    if action == "enable":
                        state["LoadState"] = "loaded"
                        state["UnitFileState"] = "enabled"
                    elif action == "disable":
                        state["UnitFileState"] = "disabled"
                    elif action == "mask":
                        state["LoadState"] = "masked"
                        state["UnitFileState"] = "masked"
                        state["ActiveState"] = "inactive"
                        state["SubState"] = "dead"
                    elif action == "unmask":
                        state["LoadState"] = "loaded"
                        state["UnitFileState"] = "disabled"
                        state["ActiveState"] = "inactive"
                        state["SubState"] = "dead"
                    elif action in ("start", "restart"):
                        if unit == "peel-bar.service" and os.environ.get("FAKE_GTK_BAR_START_FAIL") == "1":
                            state["ActiveState"] = "failed"
                            state["SubState"] = "failed"
                            save(data)
                            sys.exit(1)
                        state["ActiveState"] = "active"
                        state["SubState"] = "running"
                        if unit == "peel-bar.service" and action in ("start", "restart"):
                            ready = os.environ.get("FAKE_GTK_BAR_READY", "")
                            if ready:
                                Path(ready).parent.mkdir(parents=True, exist_ok=True)
                                Path(ready).write_text(json.dumps({"pid": 12345, "monitors": 1}) + "\\n", encoding="utf-8")
                    elif action == "stop":
                        state["ActiveState"] = "inactive"
                        state["SubState"] = "dead"
                        if unit == "peel-bar.service":
                            ready = os.environ.get("FAKE_GTK_BAR_READY", "")
                            if ready:
                                try:
                                    Path(ready).unlink()
                                except OSError:
                                    pass
                    save(data)
                    sys.exit(0)
            sys.exit(0)
            """,
        )
        sync_script = self.home / ".local/bin/chezmoi-sync"
        sync_script.parent.mkdir(parents=True, exist_ok=True)
        sync_body = textwrap.dedent(
            """
            import os, sys
            log = os.environ.get("FAKE_CHEZMOI_SYNC_LOG", "")
            if log:
                with open(log, "a", encoding="utf-8") as handle:
                    handle.write("run\\n")
            output = os.environ.get("FAKE_CHEZMOI_SYNC_OUTPUT", "")
            if output:
                print(output, end="" if output.endswith("\\n") else "\\n")
            error = os.environ.get("FAKE_CHEZMOI_SYNC_ERROR", "")
            if error:
                print(error, end="" if error.endswith("\\n") else "\\n", file=sys.stderr)
            sys.exit(int(os.environ.get("FAKE_CHEZMOI_SYNC_RC", "0")))
            """
        ).strip()
        sync_script.write_text(
            f"#!{sys.executable}\n{sync_body}\n", encoding="utf-8"
        )
        sync_script.chmod(0o755)
        self._tools_installed = True

    def _script(
        self, name: str, body: str, *, python: str | None = None
    ) -> Path:
        path = self.bin / name
        text = textwrap.dedent(body).strip() + "\n"
        path.write_text(f"#!{python or sys.executable}\n{text}", encoding="utf-8")
        path.chmod(0o755)
        return path


def snapshot_tree(root: Path) -> dict[str, tuple[int, int, bytes]]:
    result: dict[str, tuple[int, int, bytes]] = {}
    for path in sorted(root.rglob("*")):
        try:
            info = path.lstat()
        except OSError:
            continue
        if stat.S_ISSOCK(info.st_mode):
            result[str(path)] = (info.st_mode, info.st_mtime_ns, b"<socket>")
        elif path.is_symlink():
            result[str(path)] = (
                info.st_mode,
                info.st_mtime_ns,
                os.readlink(path).encode(),
            )
        elif path.is_file():
            result[str(path)] = (
                info.st_mode,
                info.st_mtime_ns,
                path.read_bytes(),
            )
        elif path.is_dir():
            result[str(path)] = (info.st_mode, info.st_mtime_ns, b"")
    return result
