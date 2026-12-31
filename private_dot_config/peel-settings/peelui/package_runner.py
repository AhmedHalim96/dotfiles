"""Command execution and output streaming helpers."""

from __future__ import annotations

import codecs
import os
import re
import shlex
import selectors
import subprocess
import time

from .package_core import (
    AUTO_UPDATE_MODE_SCRIPT,
    IGNOREPKG_SCRIPT,
    ActionResult,
    _ANSI_RE,
    _output_lines,
)

def summarize_command_result(
    returncode: int, stdout: str = "", stderr: str = ""
) -> str:
    stdout_lines = _output_lines(stdout)
    stderr_lines = _output_lines(stderr)
    if returncode == 0:
        lines = stdout_lines or stderr_lines
        for line in reversed(lines):
            folded = line.casefold()
            if folded.startswith("finished") or "packages removed" in folded:
                return line
        return lines[-1] if lines else "Completed"
    detail = " ".join(stderr_lines or stdout_lines)
    folded = detail.casefold()
    if (
        "request dismissed" in folded
        or "authentication cancelled" in folded
        or "no password was provided" in folded
    ):
        return "Authentication cancelled"
    if "incorrect password" in folded or "try again" in folded:
        return "Incorrect administrator password"
    if "not authorized" in folded:
        return "Administrator authentication was not authorized"
    if stderr_lines:
        return stderr_lines[-1]
    if stdout_lines:
        return stdout_lines[-1]
    return f"Command failed with exit code {returncode}"


def format_command_for_progress(command: list[str]) -> str:
    """Return a readable single-line command preview for progress output."""
    if (
        len(command) >= 4
        and command[1] == "-c"
        and command[3] == "peel-aur-helper"
    ):
        return "sudo -v && " + format_command_for_progress(command[4:])
    parts: list[str] = []
    for arg in command:
        if arg == IGNOREPKG_SCRIPT:
            parts.append("<IgnorePkg helper>")
        elif len(arg) > 200 or "\n" in arg:
            parts.append("<inline helper>")
        else:
            parts.append(shlex.quote(arg))
    return " ".join(parts)


def run_command_streaming(
    command: list[str],
    timeout: float = 600.0,
    *,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    on_output: Callable[[str], None] | None = None,
) -> ActionResult:
    """Run a command, streaming cleaned output lines to ``on_output``."""
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
        )
    except OSError as exc:
        return ActionResult(False, 127, str(exc))

    def emit(line: str) -> None:
        cleaned = _ANSI_RE.sub("", line).strip()
        if not cleaned or on_output is None:
            return
        try:
            on_output(cleaned)
        except Exception:  # noqa: BLE001 - progress reporting must not fail
            pass

    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    output_parts: list[str] = []
    pending = ""
    deadline = time.monotonic() + timeout if timeout and timeout > 0 else None
    timed_out = False
    selector = selectors.DefaultSelector()
    assert process.stdout is not None
    selector.register(process.stdout, selectors.EVENT_READ)
    try:
        while True:
            wait = None
            if deadline is not None:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    timed_out = True
                    break
            if not selector.select(wait):
                continue
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                break
            text = decoder.decode(chunk)
            if not text:
                continue
            output_parts.append(text)
            pending += text
            segments = re.split(r"[\r\n]", pending)
            pending = segments.pop()
            for segment in segments:
                emit(segment)
        if not timed_out:
            remaining = (
                None
                if deadline is None
                else max(0.0, deadline - time.monotonic())
            )
            try:
                process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                timed_out = True
        if timed_out:
            process.kill()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            emit("Command timed out")
            return ActionResult(False, 124, "Command timed out")
        tail = decoder.decode(b"", final=True) + pending
        for segment in re.split(r"[\r\n]+", tail):
            emit(segment)
        combined = "".join(output_parts)
        return ActionResult(
            process.returncode == 0,
            process.returncode,
            summarize_command_result(process.returncode, combined, ""),
        )
    finally:
        selector.close()
        if process.stdout is not None:
            process.stdout.close()
        if process.poll() is None:
            process.kill()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass


def run_command(
    command: list[str],
    timeout: float = 600.0,
    *,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    on_output: Callable[[str], None] | None = None,
) -> ActionResult:
    if on_output is not None:
        return run_command_streaming(
            command,
            timeout,
            cwd=cwd,
            env=env,
            on_output=on_output,
        )
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "timeout": timeout,
    }
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    if env is not None:
        kwargs["env"] = env
    try:
        result = subprocess.run(command, **kwargs)
    except subprocess.TimeoutExpired:
        return ActionResult(False, 124, "Command timed out")
    except OSError as exc:
        return ActionResult(False, 127, str(exc))
    return ActionResult(
        result.returncode == 0,
        result.returncode,
        summarize_command_result(result.returncode, result.stdout, result.stderr),
    )


