"""Trusted baseline and golden-solution validation."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from task_runner.config import BundleConfig
from task_runner.container import run_in_container
from task_runner.fingerprint import Fingerprints
from task_runner.initialize import InitializedTask
from task_runner.models import TestOutcome, TestResult
from task_runner.process import require_success, run_process
from task_runner.pytest_adapter import classify_pytest_result
from task_runner.state import StateLayout


@dataclass(frozen=True)
class ValidationArtifact:
    kind: str
    path: Path


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    reused: bool
    results: Tuple[TestResult, ...]
    problems: Tuple[str, ...]
    artifacts: Tuple[ValidationArtifact, ...]
    marker_path: Optional[Path]


def _git(argv: Sequence[str], *, cwd: Path, context: str) -> None:
    require_success(
        run_process(("git",) + tuple(argv), cwd=cwd, timeout_seconds=120),
        context,
    )


def _fresh_workspace(baseline: Path, destination: Path) -> None:
    _git(
        ("clone", "--quiet", "--no-hardlinks", str(baseline), str(destination)),
        cwd=destination.parent,
        context="clone sanitized baseline",
    )
    _git(("remote", "remove", "origin"), cwd=destination, context="remove clone remote")


def _apply_patch(workspace: Path, patch: Path, label: str) -> None:
    _git(
        ("apply", "--check", "--whitespace=nowarn", str(patch)),
        cwd=workspace,
        context=f"check {label} patch",
    )
    _git(
        ("apply", "--whitespace=nowarn", str(patch)),
        cwd=workspace,
        context=f"apply {label} patch",
    )


def _make_tree_readable(root: Path) -> None:
    """Permit the image's non-root user to read a disposable host worktree."""

    for path in (root, *root.rglob("*")):
        if path.is_symlink():
            continue
        mode = stat.S_IMODE(os.lstat(path).st_mode)
        if path.is_dir():
            os.chmod(path, mode | stat.S_IROTH | stat.S_IXOTH)
        elif path.is_file():
            os.chmod(path, mode | stat.S_IROTH)


def _render_test_command(
    command: Sequence[str],
    *,
    selector: str,
    report: str,
) -> Tuple[str, ...]:
    return tuple(
        argument.replace("{selector}", selector).replace("{report}", report)
        for argument in command
    )


def _run_selector(
    *,
    bundle: BundleConfig,
    initialized: InitializedTask,
    workspace: Path,
    artifact_directory: Path,
    phase: str,
    bucket: str,
    selector: str,
    index: int,
) -> Tuple[TestResult, Tuple[ValidationArtifact, ...]]:
    stem = f"{phase}-{bucket}-{index:03d}"
    test_directory = artifact_directory / "tests"
    test_directory.mkdir(parents=True, exist_ok=True)
    report_path = test_directory / f"{stem}.xml"
    stdout_path = test_directory / f"{stem}.stdout.log"
    stderr_path = test_directory / f"{stem}.stderr.log"
    command = _render_test_command(
        bundle.tests.command,
        selector=selector,
        report=f"/theta-results/{report_path.name}",
    )
    container = run_in_container(
        image=initialized.image_tag,
        workspace=workspace,
        workdir=bundle.environment.workdir,
        report_directory=test_directory,
        argv=command,
        timeout_seconds=bundle.tests.timeout_seconds,
    )
    stdout_path.write_text(container.process.stdout, encoding="utf-8")
    stderr_path.write_text(container.process.stderr, encoding="utf-8")
    result = classify_pytest_result(
        phase=phase,
        bucket=bucket,
        selector=selector,
        process=container.process,
        report_path=report_path,
    )
    artifacts = [
        ValidationArtifact(kind="test_stdout", path=stdout_path),
        ValidationArtifact(kind="test_stderr", path=stderr_path),
    ]
    if report_path.is_file():
        artifacts.append(ValidationArtifact(kind="test_junit", path=report_path))
    return result, tuple(artifacts)


def _phase_results(
    *,
    bundle: BundleConfig,
    initialized: InitializedTask,
    workspace: Path,
    artifact_directory: Path,
    phase: str,
) -> Tuple[Tuple[TestResult, ...], Tuple[ValidationArtifact, ...]]:
    results: List[TestResult] = []
    artifacts: List[ValidationArtifact] = []
    selections = (
        (("fail_to_pass", selector) for selector in bundle.tests.fail_to_pass),
        (("pass_to_pass", selector) for selector in bundle.tests.pass_to_pass),
    )
    index = 0
    for selection_group in selections:
        for bucket, selector in selection_group:
            index += 1
            result, produced = _run_selector(
                bundle=bundle,
                initialized=initialized,
                workspace=workspace,
                artifact_directory=artifact_directory,
                phase=phase,
                bucket=bucket,
                selector=selector,
                index=index,
            )
            results.append(result)
            artifacts.extend(produced)
    return tuple(results), tuple(artifacts)


def _contract_problems(
    bundle: BundleConfig,
    results: Sequence[TestResult],
) -> Tuple[str, ...]:
    problems = []
    expected_keys = []
    for phase in ("baseline", "golden"):
        expected_keys.extend(
            (phase, "fail_to_pass", selector)
            for selector in bundle.tests.fail_to_pass
        )
        expected_keys.extend(
            (phase, "pass_to_pass", selector)
            for selector in bundle.tests.pass_to_pass
        )
    actual_keys = [(result.phase, result.bucket, result.selector) for result in results]
    if actual_keys != expected_keys:
        problems.append(
            "validation result set does not exactly match the configured selectors"
        )
    for result in results:
        expected = (
            TestOutcome.ASSERTION_FAILURE
            if result.phase == "baseline" and result.bucket == "fail_to_pass"
            else TestOutcome.PASS
        )
        if result.outcome is not expected:
            problems.append(
                f"{result.phase} {result.bucket} selector {result.selector!r} "
                f"was {result.outcome.value}; expected {expected.value}"
            )
    return tuple(problems)


def _result_from_dict(value: object) -> TestResult:
    if not isinstance(value, dict):
        raise ValueError("cached test result must be an object")
    return TestResult(
        phase=str(value["phase"]),
        bucket=str(value["bucket"]),
        selector=str(value["selector"]),
        outcome=TestOutcome(str(value["outcome"])),
        duration_ms=int(value["duration_ms"]),
        exit_code=(None if value.get("exit_code") is None else int(value["exit_code"])),
        detail=str(value.get("detail", "")),
    )


def _load_marker(
    marker: Path,
    *,
    bundle: BundleConfig,
    fingerprints: Fingerprints,
    initialized: InitializedTask,
) -> Optional[ValidationResult]:
    if not marker.is_file():
        return None
    try:
        value = json.loads(marker.read_text(encoding="utf-8"))
        if (
            value.get("schema_version") != 1
            or value.get("status") != "succeeded"
            or value.get("validation_fingerprint") != fingerprints.validation
            or value.get("build_fingerprint") != fingerprints.build
            or value.get("baseline_commit") != initialized.baseline.commit
            or value.get("image_id") != initialized.image_id
        ):
            return None
        results = tuple(_result_from_dict(item) for item in value["test_results"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError, OSError):
        return None
    problems = _contract_problems(bundle, results)
    if problems:
        return None
    return ValidationResult(
        valid=True,
        reused=True,
        results=results,
        problems=(),
        artifacts=(ValidationArtifact(kind="validation_marker", path=marker),),
        marker_path=marker,
    )


def validate_task(
    *,
    bundle: BundleConfig,
    fingerprints: Fingerprints,
    initialized: InitializedTask,
    state: StateLayout,
    artifact_directory: Path,
    reuse: bool,
) -> ValidationResult:
    marker = state.validation_marker(bundle.task_id, fingerprints.validation)
    if reuse:
        cached = _load_marker(
            marker,
            bundle=bundle,
            fingerprints=fingerprints,
            initialized=initialized,
        )
        if cached is not None:
            return cached
    elif marker.exists():
        marker.unlink()

    state.temporary.mkdir(parents=True, exist_ok=True)
    artifact_directory.mkdir(parents=True, exist_ok=True)
    results: List[TestResult] = []
    artifacts: List[ValidationArtifact] = []
    with tempfile.TemporaryDirectory(
        prefix="validation-",
        dir=str(state.temporary),
    ) as temporary:
        temporary_root = Path(temporary)

        baseline_workspace = temporary_root / "baseline"
        _fresh_workspace(initialized.baseline.path, baseline_workspace)
        _apply_patch(baseline_workspace, bundle.patches.hidden_tests, "hidden tests")
        _make_tree_readable(baseline_workspace)
        phase_results, phase_artifacts = _phase_results(
            bundle=bundle,
            initialized=initialized,
            workspace=baseline_workspace,
            artifact_directory=artifact_directory,
            phase="baseline",
        )
        results.extend(phase_results)
        artifacts.extend(phase_artifacts)

        golden_workspace = temporary_root / "golden"
        _fresh_workspace(initialized.baseline.path, golden_workspace)
        _apply_patch(golden_workspace, bundle.patches.golden, "golden solution")
        _apply_patch(golden_workspace, bundle.patches.hidden_tests, "hidden tests")
        _make_tree_readable(golden_workspace)
        phase_results, phase_artifacts = _phase_results(
            bundle=bundle,
            initialized=initialized,
            workspace=golden_workspace,
            artifact_directory=artifact_directory,
            phase="golden",
        )
        results.extend(phase_results)
        artifacts.extend(phase_artifacts)

    problems = _contract_problems(bundle, results)
    if problems:
        return ValidationResult(
            valid=False,
            reused=False,
            results=tuple(results),
            problems=problems,
            artifacts=tuple(artifacts),
            marker_path=None,
        )

    marker.parent.mkdir(parents=True, exist_ok=True)
    marker_payload = {
        "schema_version": 1,
        "status": "succeeded",
        "task_id": bundle.task_id,
        "build_fingerprint": fingerprints.build,
        "validation_fingerprint": fingerprints.validation,
        "baseline_commit": initialized.baseline.commit,
        "image_id": initialized.image_id,
        "test_results": [result.to_dict() for result in results],
    }
    staging_marker = marker.with_name(marker.name + ".tmp")
    staging_marker.write_text(
        json.dumps(marker_payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(staging_marker, marker)
    artifacts.append(ValidationArtifact(kind="validation_marker", path=marker))
    return ValidationResult(
        valid=True,
        reused=False,
        results=tuple(results),
        problems=(),
        artifacts=tuple(artifacts),
        marker_path=marker,
    )
