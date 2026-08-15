"""High-level command implementations shared by the CLI and tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from task_runner.config import load_bundle
from task_runner.database import Database
from task_runner.errors import ValidationError
from task_runner.fingerprint import compute_fingerprints, sha256_file
from task_runner.initialize import initialize_task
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
