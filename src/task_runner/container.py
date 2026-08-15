"""Constrained Docker execution with unconditional container cleanup."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from task_runner.errors import ContainerCleanupError
from task_runner.process import ProcessResult, run_process


@dataclass(frozen=True)
class ContainerResult:
    name: str
    process: ProcessResult


def _mount(source: Path, target: str, *, readonly: bool = False) -> str:
    value = f"type=bind,source={source.resolve()},target={target}"
    return value + (",readonly" if readonly else "")


def run_in_container(
    *,
    image: str,
    workspace: Path,
    workdir: str,
    report_directory: Path,
    argv: Sequence[str],
    timeout_seconds: int,
    workspace_readonly: bool = True,
) -> ContainerResult:
    """Run one command and remove its named container even after a timeout."""

    workspace = workspace.resolve()
    report_directory = report_directory.resolve()
    report_directory.mkdir(parents=True, exist_ok=True)
    os.chmod(report_directory, 0o733)
    name = "theta-eval-" + uuid.uuid4().hex
    command = (
        "docker",
        "run",
        "--name",
        name,
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "256",
        "--memory",
        "1g",
        "--cpus",
        "2",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=128m",
        "--mount",
        _mount(workspace, workdir, readonly=workspace_readonly),
        "--mount",
        _mount(report_directory, "/theta-results"),
        "--workdir",
        workdir,
        image,
        *tuple(argv),
    )
    process = None
    try:
        process = run_process(command, timeout_seconds=timeout_seconds)
    finally:
        cleanup = run_process(
            ("docker", "rm", "--force", name),
            timeout_seconds=30,
        )
    if cleanup.timed_out:
        raise ContainerCleanupError(
            f"timed out while removing disposable container {name}"
        )
    if cleanup.exit_code != 0 and "No such container" not in cleanup.stderr:
        detail = cleanup.stderr.strip() or cleanup.stdout.strip() or "no output"
        raise ContainerCleanupError(
            f"could not remove disposable container {name}: {detail[-1000:]}"
        )
    assert process is not None
    return ContainerResult(name=name, process=process)
