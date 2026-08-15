"""Shell-free subprocess execution with process-group timeout enforcement."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence

from task_runner.errors import ProcessExecutionError


@dataclass(frozen=True)
class ProcessResult:
    argv: Sequence[str]
    exit_code: Optional[int]
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool


def run_process(
    argv: Sequence[str],
    *,
    cwd: Optional[Path] = None,
    timeout_seconds: Optional[float] = None,
    environment: Optional[Mapping[str, str]] = None,
) -> ProcessResult:
    if not argv or any(not isinstance(item, str) or not item for item in argv):
        raise ValueError("argv must contain non-empty strings")

    started = time.monotonic()
    try:
        process = subprocess.Popen(
            list(argv),
            cwd=str(cwd) if cwd is not None else None,
            env=dict(environment) if environment is not None else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=True,
        )
    except OSError as exc:
        raise ProcessExecutionError(
            f"could not start {argv[0]!r}: {exc.strerror or exc}"
        ) from exc
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(process.pid, signal.SIGKILL)
        stdout, stderr = process.communicate()

    duration_ms = int((time.monotonic() - started) * 1000)
    return ProcessResult(
        argv=tuple(argv),
        exit_code=None if timed_out else process.returncode,
        stdout=stdout,
        stderr=stderr,
        duration_ms=duration_ms,
        timed_out=timed_out,
    )


def require_success(result: ProcessResult, context: str) -> ProcessResult:
    if result.timed_out:
        raise ProcessExecutionError(f"{context} timed out")
    if result.exit_code != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "no output"
        raise ProcessExecutionError(
            f"{context} exited with {result.exit_code}: {detail[-2000:]}"
        )
    return result
