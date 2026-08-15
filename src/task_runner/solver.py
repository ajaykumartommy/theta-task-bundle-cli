"""Solver workspaces and lossless candidate patch capture."""

from __future__ import annotations

import os
import stat
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Optional, Sequence, Tuple

from task_runner.errors import ProcessExecutionError, SolverError
from task_runner.fingerprint import sha256_file
from task_runner.initialize import Baseline
from task_runner.process import ProcessResult, require_success, run_process
from task_runner.workspace import clone_baseline, make_tree_writable


MAX_PATCH_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True)
class SolverWorkspace:
    path: Path
    git_directory: Path


@dataclass(frozen=True)
class SolverResult:
    kind: str
    steps: int
    duration_ms: int
    detail: str


@dataclass(frozen=True)
class FrozenPatch:
    path: Path
    sha256: str
    size_bytes: int
    changed_paths: Tuple[str, ...]


def verify_selected_tests_hidden(
    solver: SolverWorkspace,
    selectors: Sequence[str],
) -> None:
    """Fail closed if any selected grading-test file is solver-readable."""

    visible_paths = []
    invalid_selectors = []
    for selector in selectors:
        path_text = selector.split("::", 1)[0]
        relative = PurePosixPath(path_text)
        if (
            not path_text
            or relative.is_absolute()
            or ".." in relative.parts
            or relative == PurePosixPath(".")
            or relative.as_posix() != path_text
        ):
            invalid_selectors.append(selector)
            continue
        candidate = solver.path.joinpath(*relative.parts)
        if os.path.lexists(candidate):
            visible_paths.append(relative.as_posix())

    if invalid_selectors:
        raise SolverError(
            "grading selectors must start with normalized repository-relative paths: "
            + ", ".join(sorted(invalid_selectors))
        )
    if visible_paths:
        paths = ", ".join(sorted(set(visible_paths)))
        raise SolverError(
            "selected grading-test files remain visible to the solver: "
            f"{paths}; remove them with patches.solver_redaction"
        )


def prepare_solver_workspace(
    baseline: Baseline,
    root: Path,
    *,
    redaction_patch: Optional[Path] = None,
) -> SolverWorkspace:
    """Create a public worktree and commit any private-test redaction."""

    workspace = root / "workspace"
    git_directory = root / "solver.git"
    clone_baseline(baseline.path, workspace)
    os.replace(workspace / ".git", git_directory)
    solver = SolverWorkspace(path=workspace, git_directory=git_directory)
    if redaction_patch is not None:
        try:
            _solver_git(
                solver,
                ("apply", "--check", "--whitespace=nowarn", str(redaction_patch)),
                context="check solver redaction patch",
            )
            _solver_git(
                solver,
                ("apply", "--whitespace=nowarn", str(redaction_patch)),
                context="apply solver redaction patch",
            )
            _solver_git(
                solver,
                ("add", "--all", "--force", "--", "."),
                context="stage solver redaction",
            )
            _solver_git(
                solver,
                (
                    "-c",
                    "user.name=Theta Task Runner",
                    "-c",
                    "user.email=runner@localhost",
                    "-c",
                    "commit.gpgSign=false",
                    "commit",
                    "--no-gpg-sign",
                    "--message",
                    "private test redaction",
                ),
                context="commit solver redaction",
            )
        except ProcessExecutionError as exc:
            raise SolverError(str(exc)) from exc
    make_tree_writable(workspace)
    return solver


def _solver_git(
    solver: SolverWorkspace,
    argv: Tuple[str, ...],
    *,
    context: str,
) -> ProcessResult:
    return require_success(
        run_process(
            (
                "git",
                "--git-dir",
                str(solver.git_directory),
                "--work-tree",
                str(solver.path),
                *argv,
            ),
            cwd=solver.path,
            timeout_seconds=120,
        ),
        context,
    )


def solve_with_patch(solver: SolverWorkspace, input_patch: Path) -> SolverResult:
    patch = input_patch.expanduser().resolve()
    if not patch.is_file():
        raise SolverError(f"solver patch does not exist: {patch}")
    started = time.monotonic()
    try:
        _solver_git(
            solver,
            ("apply", "--check", "--whitespace=nowarn", str(patch)),
            context="check deterministic solver patch",
        )
        _solver_git(
            solver,
            ("apply", "--whitespace=nowarn", str(patch)),
            context="apply deterministic solver patch",
        )
    except ProcessExecutionError as exc:
        raise SolverError(str(exc)) from exc
    return SolverResult(
        kind="patch",
        steps=1,
        duration_ms=int((time.monotonic() - started) * 1000),
        detail=f"applied deterministic candidate patch {patch.name}",
    )


def _reject_special_files(root: Path) -> None:
    for path in root.rglob("*"):
        metadata = os.lstat(path)
        if not (
            stat.S_ISDIR(metadata.st_mode)
            or stat.S_ISREG(metadata.st_mode)
            or stat.S_ISLNK(metadata.st_mode)
        ):
            relative = path.relative_to(root).as_posix()
            raise SolverError(f"solver created unsupported special file: {relative}")


def capture_frozen_patch(solver: SolverWorkspace, destination: Path) -> FrozenPatch:
    """Stage every filesystem change and emit one binary-capable Git patch."""

    _reject_special_files(solver.path)
    try:
        _solver_git(
            solver,
            ("add", "--all", "--force", "--", "."),
            context="stage complete solver change set",
        )
        names = _solver_git(
            solver,
            ("diff", "--cached", "--name-only", "-z", "HEAD"),
            context="list solver changes",
        ).stdout
        patch = _solver_git(
            solver,
            (
                "diff",
                "--cached",
                "--binary",
                "--full-index",
                "--find-renames",
                "--no-ext-diff",
                "HEAD",
            ),
            context="capture complete solver patch",
        ).stdout
    except ProcessExecutionError as exc:
        raise SolverError(str(exc)) from exc

    encoded = patch.encode("utf-8")
    if len(encoded) > MAX_PATCH_BYTES:
        raise SolverError(
            f"solver patch is {len(encoded)} bytes; limit is {MAX_PATCH_BYTES}"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(encoded)
    changed_paths = tuple(
        value.decode("utf-8", errors="replace")
        for value in names.encode("utf-8").split(b"\0")
        if value
    )
    return FrozenPatch(
        path=destination,
        sha256=sha256_file(destination),
        size_bytes=len(encoded),
        changed_paths=changed_paths,
    )
