"""Fresh-baseline grading of one immutable solver patch."""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

from task_runner.config import BundleConfig
from task_runner.errors import PatchApplicationError, ProcessExecutionError
from task_runner.fingerprint import sha256_file
from task_runner.initialize import InitializedTask
from task_runner.models import TestOutcome, TestResult
from task_runner.solver import FrozenPatch
from task_runner.state import StateLayout
from task_runner.validate import ValidationArtifact, run_test_phase
from task_runner.workspace import apply_patch, clone_baseline, make_tree_readable


@dataclass(frozen=True)
class GradeResult:
    solved: bool
    results: Tuple[TestResult, ...]
    problems: Tuple[str, ...]
    artifacts: Tuple[ValidationArtifact, ...]


def grade_frozen_patch(
    *,
    bundle: BundleConfig,
    initialized: InitializedTask,
    frozen_patch: FrozenPatch,
    state: StateLayout,
    artifact_directory: Path,
) -> GradeResult:
    if sha256_file(frozen_patch.path) != frozen_patch.sha256:
        raise PatchApplicationError("frozen solver patch changed before grading")

    state.temporary.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="grading-",
        dir=str(state.temporary),
    ) as temporary:
        workspace = Path(temporary) / "workspace"
        clone_baseline(initialized.baseline.path, workspace)
        try:
            if frozen_patch.size_bytes:
                apply_patch(workspace, frozen_patch.path, "frozen solver")
            apply_patch(workspace, bundle.patches.hidden_tests, "hidden tests")
        except ProcessExecutionError as exc:
            raise PatchApplicationError(str(exc)) from exc

        shutil.rmtree(workspace / ".git")
        make_tree_readable(workspace)
        results, artifacts = run_test_phase(
            bundle=bundle,
            initialized=initialized,
            workspace=workspace,
            artifact_directory=artifact_directory,
            phase="grading",
        )

    problems = tuple(
        f"grading {result.bucket} selector {result.selector!r} was "
        f"{result.outcome.value}; expected pass"
        for result in results
        if result.outcome is not TestOutcome.PASS
    )
    return GradeResult(
        solved=not problems,
        results=results,
        problems=problems,
        artifacts=artifacts,
    )
