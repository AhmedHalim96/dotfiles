"""Subprocess wrapper used by ``peel bootstrap``."""

from __future__ import annotations

import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass
class CommandResult:
    argv: list[str]
    returncode: int = 0
    stdout: str = ""
    stderr: str = ""


class CommandFailed(RuntimeError):
    def __init__(self, result: CommandResult):
        self.result = result
        command = shlex.join(result.argv)
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        super().__init__(f"{command} failed (exit {result.returncode}){suffix}")


class CommandRunner:
    """Run commands with visible output by default, or print them in dry-run."""

    def __init__(self, *, dry_run: bool = False, out=None, err=None):
        self.dry_run = dry_run
        self.out = out if out is not None else sys.stdout
        self.err = err if err is not None else sys.stderr

    def which(self, name: str) -> str | None:
        return shutil.which(name)

    def path_exists(self, path: Path | str) -> bool:
        return Path(path).exists()

    def run(
        self,
        argv: list[str] | tuple[str, ...],
        *,
        capture: bool = False,
        check: bool = False,
        env: dict[str, str] | None = None,
        cwd: Path | str | None = None,
    ) -> CommandResult:
        command = [str(part) for part in argv]
        if self.dry_run:
            print(f"[dry-run] {shlex.join(command)}", file=self.out)
            return CommandResult(command, 0, "", "")
        try:
            if capture:
                completed = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    env=env,
                    cwd=str(cwd) if cwd is not None else None,
                )
            else:
                completed = subprocess.run(
                    command,
                    text=True,
                    env=env,
                    cwd=str(cwd) if cwd is not None else None,
                )
        except OSError as exc:
            result = CommandResult(command, 127, "", str(exc))
            print(f"error: {shlex.join(command)}: {exc}", file=self.err)
            if check:
                raise CommandFailed(result) from exc
            return result
        result = CommandResult(
            command,
            completed.returncode,
            completed.stdout or "",
            completed.stderr or "",
        )
        if check and result.returncode != 0:
            raise CommandFailed(result)
        return result
