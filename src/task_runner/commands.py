"""High-level command implementations shared by the CLI and tests."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from task_runner.config import load_bundle
from task_runner.database import Database
from task_runner.errors import SolverError, ValidationError
from task_runner.fingerprint import compute_fingerprints, sha256_file
from task_runner.initialize import initialize_task
from task_runner.grading import grade_frozen_patch
from task_runner.openai_agent import solve_with_openai
from task_runner.solver import (
    capture_frozen_patch,
    prepare_solver_workspace,
    solve_with_patch,
    verify_selected_tests_hidden,
)
from task_runner.state import StateLayout
from task_runner.validate import validate_task


def _write_text_artifact(path: Path, content: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return sha256_file(path)


def _write_json_artifact(path: Path, value: Dict[str, Any]) -> str:
    return _write_text_artifact(
        path,
        json.dumps(value, indent=2, sort_keys=True) + "\n",
    )


def init_bundle(bundle_path: Path, state_path: Path) -> Dict[str, Any]:
    bundle = load_bundle(bundle_path)
    fingerprints = compute_fingerprints(bundle)
    state = StateLayout.from_path(state_path)
    database = Database(state.database)

    with database.command(
        task_id=bundle.task_id,
        kind="init",
        bundle_fingerprint=fingerprints.build,
    ) as command:
        command_id = command.id
        artifact_dir = state.command_artifacts(command_id)

        def event(phase, message, data):
            command.event(phase=phase, message=message, data=data)

        initialized = initialize_task(bundle, fingerprints, state, event)

        artifacts = []
        if initialized.build_result is not None:
            stdout_path = artifact_dir / "docker-build.stdout.log"
            stderr_path = artifact_dir / "docker-build.stderr.log"
            stdout_sha = _write_text_artifact(
                stdout_path,
                initialized.build_result.stdout,
            )
            stderr_sha = _write_text_artifact(
                stderr_path,
                initialized.build_result.stderr,
            )
            command.artifact(
                kind="docker_build_stdout",
                path=str(stdout_path),
                sha256=stdout_sha,
            )
            command.artifact(
                kind="docker_build_stderr",
                path=str(stderr_path),
                sha256=stderr_sha,
            )
            artifacts.extend(
                [
                    {"kind": "docker_build_stdout", "path": str(stdout_path)},
                    {"kind": "docker_build_stderr", "path": str(stderr_path)},
                ]
            )

        report = {
            "schema_version": 1,
            "command_id": command_id,
            "command": "init",
            "task_id": bundle.task_id,
            "status": "succeeded",
            "fingerprints": {
                "build": fingerprints.build,
                "validation": fingerprints.validation,
                "run": fingerprints.run,
            },
            "baseline": {
                "commit": initialized.baseline.commit,
                "reused": initialized.baseline.reused,
            },
            "image": {
                "tag": initialized.image_tag,
                "id": initialized.image_id,
                "reused": initialized.image_reused,
            },
            "artifacts": artifacts,
        }
        report_path = artifact_dir / "report.json"
        report_sha = _write_json_artifact(report_path, report)
        command.artifact(kind="report", path=str(report_path), sha256=report_sha)
        command.succeed(
            {
                "image_tag": initialized.image_tag,
                "image_id": initialized.image_id,
                "baseline_commit": initialized.baseline.commit,
                "baseline_reused": initialized.baseline.reused,
                "image_reused": initialized.image_reused,
            }
        )
        return report


def validate_bundle(
    bundle_path: Path,
    state_path: Path,
    *,
    reuse: bool = True,
) -> Dict[str, Any]:
    bundle = load_bundle(bundle_path)
    fingerprints = compute_fingerprints(bundle)
    state = StateLayout.from_path(state_path)
    database = Database(state.database)

    with database.command(
        task_id=bundle.task_id,
        kind="validate",
        bundle_fingerprint=fingerprints.validation,
    ) as command:
        artifact_dir = state.command_artifacts(command.id)

        def event(phase, message, data):
            command.event(phase=phase, message=message, data=data)

        initialized = initialize_task(bundle, fingerprints, state, event)
        command.event(
            phase="validation",
            message="checking baseline and golden test contracts",
            data={"reuse_allowed": reuse},
        )
        validation = validate_task(
            bundle=bundle,
            fingerprints=fingerprints,
            initialized=initialized,
            state=state,
            artifact_directory=artifact_dir,
            reuse=reuse,
        )

        for result in validation.results:
            command.test_result(result)
        artifact_values = []
        for artifact in validation.artifacts:
            digest = sha256_file(artifact.path)
            command.artifact(
                kind=artifact.kind,
                path=str(artifact.path),
                sha256=digest,
            )
            artifact_values.append(
                {"kind": artifact.kind, "path": str(artifact.path), "sha256": digest}
            )

        report = {
            "schema_version": 1,
            "command_id": command.id,
            "command": "validate",
            "task_id": bundle.task_id,
            "status": "succeeded" if validation.valid else "failed",
            "reused": validation.reused,
            "fingerprints": {
                "build": fingerprints.build,
                "validation": fingerprints.validation,
                "run": fingerprints.run,
            },
            "baseline": {
                "commit": initialized.baseline.commit,
                "image_tag": initialized.image_tag,
                "image_id": initialized.image_id,
            },
            "test_results": [result.to_dict() for result in validation.results],
            "problems": list(validation.problems),
            "artifacts": artifact_values,
        }
        report_path = artifact_dir / "report.json"
        report_sha = _write_json_artifact(report_path, report)
        command.artifact(kind="report", path=str(report_path), sha256=report_sha)

        if not validation.valid:
            message = "; ".join(validation.problems)
            command.fail(code=ValidationError.code, message=message)
            raise ValidationError(message)

        command.event(
            phase="validation",
            message="bundle test contract is valid",
            data={"reused": validation.reused, "selectors": len(validation.results)},
        )
        command.succeed(
            {
                "validation_fingerprint": fingerprints.validation,
                "validation_reused": validation.reused,
                "test_result_count": len(validation.results),
            }
        )
        return report


def run_bundle(
    bundle_path: Path,
    state_path: Path,
    *,
    solver_kind: str,
    solver_patch: Optional[Path],
    openai_model: str,
    agent_max_steps: int,
    agent_timeout_seconds: int,
    reuse_validation: bool = True,
) -> Dict[str, Any]:
    bundle = load_bundle(bundle_path)
    fingerprints = compute_fingerprints(bundle)
    state = StateLayout.from_path(state_path)
    database = Database(state.database)
    if solver_kind == "patch" and solver_patch is None:
        raise SolverError("--solver-patch is required for the patch solver")
    if solver_kind not in ("patch", "openai"):
        raise SolverError(f"unsupported solver: {solver_kind}")

    with database.command(
        task_id=bundle.task_id,
        kind="run",
        bundle_fingerprint=fingerprints.run,
    ) as command:
        artifact_dir = state.command_artifacts(command.id)
        artifact_values = []

        def event(phase, message, data):
            command.event(phase=phase, message=message, data=data)

        def record_artifact(kind: str, path: Path) -> None:
            digest = sha256_file(path)
            command.artifact(kind=kind, path=str(path), sha256=digest)
            artifact_values.append(
                {"kind": kind, "path": str(path), "sha256": digest}
            )

        initialized = initialize_task(bundle, fingerprints, state, event)
        command.event(
            phase="validation",
            message="enforcing exact baseline validation before solver access",
            data={"reuse_allowed": reuse_validation},
        )
        validation = validate_task(
            bundle=bundle,
            fingerprints=fingerprints,
            initialized=initialized,
            state=state,
            artifact_directory=artifact_dir,
            reuse=reuse_validation,
        )
        for result in validation.results:
            command.test_result(result)
        for artifact in validation.artifacts:
            record_artifact(artifact.kind, artifact.path)
        if not validation.valid:
            message = "; ".join(validation.problems)
            raise ValidationError(message)

        state.temporary.mkdir(parents=True, exist_ok=True)
        command.event(
            phase="solver",
            message="creating public-only solver workspace",
            data={"solver": solver_kind},
        )
        transcript_path = artifact_dir / "agent-transcript.json"
        with tempfile.TemporaryDirectory(
            prefix="solver-",
            dir=str(state.temporary),
        ) as temporary:
            solver_workspace = prepare_solver_workspace(
                initialized.baseline,
                Path(temporary),
                redaction_patch=bundle.patches.solver_redaction,
            )
            verify_selected_tests_hidden(
                solver_workspace,
                (*bundle.tests.fail_to_pass, *bundle.tests.pass_to_pass),
            )
            command.event(
                phase="boundary",
                message="selected grading-test files are absent from solver workspace",
                data={
                    "selected_file_count": len(
                        {
                            selector.split("::", 1)[0]
                            for selector in (
                                *bundle.tests.fail_to_pass,
                                *bundle.tests.pass_to_pass,
                            )
                        }
                    ),
                    "redaction_applied": bundle.patches.solver_redaction is not None,
                },
            )
            if solver_kind == "patch":
                assert solver_patch is not None
                solver_result = solve_with_patch(solver_workspace, solver_patch)
            else:
                try:
                    solver_result = solve_with_openai(
                        bundle=bundle,
                        initialized=initialized,
                        solver=solver_workspace,
                        model=openai_model,
                        max_steps=agent_max_steps,
                        timeout_seconds=agent_timeout_seconds,
                        scratch_directory=artifact_dir / "agent-commands",
                        transcript_path=transcript_path,
                        event=event,
                    )
                finally:
                    if transcript_path.is_file():
                        record_artifact("agent_transcript", transcript_path)
            frozen_patch = capture_frozen_patch(
                solver_workspace,
                artifact_dir / "solver.patch",
            )
            command.event(
                phase="solver",
                message="solver change set frozen as a complete Git patch",
                data={
                    "sha256": frozen_patch.sha256,
                    "size_bytes": frozen_patch.size_bytes,
                    "changed_paths": list(frozen_patch.changed_paths),
                },
            )
        command.event(
            phase="boundary",
            message="solver workspace destroyed before hidden tests are staged",
        )
        record_artifact("solver_patch", frozen_patch.path)

        command.event(
            phase="grading",
            message="applying frozen patch and hidden tests to a fresh baseline",
        )
        grade = grade_frozen_patch(
            bundle=bundle,
            initialized=initialized,
            frozen_patch=frozen_patch,
            state=state,
            artifact_directory=artifact_dir,
        )
        for result in grade.results:
            command.test_result(result)
        for artifact in grade.artifacts:
            record_artifact(artifact.kind, artifact.path)

        report = {
            "schema_version": 1,
            "command_id": command.id,
            "command": "run",
            "task_id": bundle.task_id,
            "status": "succeeded",
            "fingerprints": {
                "build": fingerprints.build,
                "validation": fingerprints.validation,
                "run": fingerprints.run,
            },
            "baseline": {
                "commit": initialized.baseline.commit,
                "image_tag": initialized.image_tag,
                "image_id": initialized.image_id,
            },
            "baseline_validation": {
                "valid": True,
                "reused": validation.reused,
                "test_results": [
                    result.to_dict() for result in validation.results
                ],
            },
            "solver": {
                "kind": solver_result.kind,
                "model": openai_model if solver_result.kind == "openai" else None,
                "steps": solver_result.steps,
                "duration_ms": solver_result.duration_ms,
                "detail": solver_result.detail,
            },
            "candidate_patch": {
                "path": str(frozen_patch.path),
                "sha256": frozen_patch.sha256,
                "size_bytes": frozen_patch.size_bytes,
                "changed_paths": list(frozen_patch.changed_paths),
            },
            "evaluation": {
                "solved": grade.solved,
                "test_results": [result.to_dict() for result in grade.results],
                "problems": list(grade.problems),
            },
            "artifacts": artifact_values,
        }
        report_path = artifact_dir / "report.json"
        report_sha = _write_json_artifact(report_path, report)
        command.artifact(kind="report", path=str(report_path), sha256=report_sha)
        command.event(
            phase="grading",
            message="solver evaluation completed",
            data={"solved": grade.solved},
        )
        command.succeed(
            {
                "solved": grade.solved,
                "solver": solver_result.kind,
                "solver_patch_sha256": frozen_patch.sha256,
                "grading_test_count": len(grade.results),
            }
        )
        return report
