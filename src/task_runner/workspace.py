"""Fresh Git workspaces and strict patch application helpers."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Sequence

from task_runner.process import ProcessResult, require_success, run_process


def git(
    argv: Sequence[str],
    *,
    cwd: Path,
    context: str,
    timeout_seconds: int = 120,
) -> ProcessResult:
    return require_success(
        run_process(
            ("git",) + tuple(argv),
            cwd=cwd,
            timeout_seconds=timeout_seconds,
        ),
        context,
    )


def clone_baseline(baseline: Path, destination: Path) -> None:
    git(
        ("clone", "--quiet", "--no-hardlinks", str(baseline), str(destination)),
        cwd=destination.parent,
        context="clone sanitized baseline",
    )
    git(("remote", "remove", "origin"), cwd=destination, context="remove clone remote")


def apply_patch(workspace: Path, patch: Path, label: str) -> None:
    git(
        ("apply", "--check", "--whitespace=nowarn", str(patch)),
        cwd=workspace,
        context=f"check {label} patch",
    )
    git(
        ("apply", "--whitespace=nowarn", str(patch)),
        cwd=workspace,
        context=f"apply {label} patch",
    )


def make_tree_readable(root: Path) -> None:
    """Permit the image's non-root user to read a disposable host worktree."""

    for path in (root, *root.rglob("*")):
        if path.is_symlink():
            continue
        mode = stat.S_IMODE(os.lstat(path).st_mode)
        if path.is_dir():
            os.chmod(path, mode | stat.S_IROTH | stat.S_IXOTH)
        elif path.is_file():
            os.chmod(path, mode | stat.S_IROTH)


def make_tree_writable(root: Path) -> None:
    """Permit a container's non-root user to edit a disposable worktree."""

    for path in (root, *root.rglob("*")):
        if path.is_symlink():
            continue
        mode = stat.S_IMODE(os.lstat(path).st_mode)
        if path.is_dir():
            os.chmod(path, mode | stat.S_IRWXO)
        elif path.is_file():
            executable = stat.S_IXOTH if mode & 0o111 else 0
            os.chmod(path, mode | stat.S_IROTH | stat.S_IWOTH | executable)
