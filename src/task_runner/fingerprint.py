"""Content-addressed fingerprints for build, validation, and run inputs."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from task_runner import __version__
from task_runner.config import BundleConfig


@dataclass(frozen=True)
class Fingerprints:
    build: str
    validation: str
    run: str


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_tree(root: Path) -> str:
    """Hash paths, modes, symlink targets, and file contents in stable order."""

    digest = hashlib.sha256()
    entries = sorted(
        (path for path in root.rglob("*") if ".git" not in path.relative_to(root).parts),
        key=lambda path: path.relative_to(root).as_posix(),
    )
    for path in entries:
        relative = path.relative_to(root).as_posix()
        metadata = os.lstat(path)
        mode = stat.S_IMODE(metadata.st_mode)
        if stat.S_ISDIR(metadata.st_mode):
            kind = "directory"
            content = b""
        elif stat.S_ISLNK(metadata.st_mode):
            kind = "symlink"
            content = os.readlink(path).encode("utf-8", errors="surrogateescape")
        elif stat.S_ISREG(metadata.st_mode):
            kind = "file"
            content = path.read_bytes()
        else:
            kind = "special"
            content = b""
        digest.update(kind.encode("ascii"))
        digest.update(b"\0")
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(f"{mode:o}".encode("ascii"))
        digest.update(b"\0")
        digest.update(content)
        digest.update(b"\0")
    return digest.hexdigest()


def _canonical_digest(value: Dict[str, Any]) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_fingerprints(bundle: BundleConfig) -> Fingerprints:
    if bundle.repository.kind == "local":
        assert bundle.repository.path is not None
        repository_identity: Dict[str, Any] = {
            "type": "local",
            "tree_sha256": sha256_tree(bundle.repository.path),
        }
    else:
        repository_identity = {
            "type": "git",
            "url": bundle.repository.url,
            "commit": bundle.repository.commit,
        }

    build_payload = {
        "fingerprint_schema": "build-v1",
        "tool_version": __version__,
        "bundle_schema": bundle.schema_version,
        "task_id": bundle.task_id,
        "repository": repository_identity,
        "environment": {
            "dockerfile_sha256": sha256_file(bundle.environment.dockerfile),
            "workdir": bundle.environment.workdir,
        },
    }
    build = _canonical_digest(build_payload)

    validation_payload = {
        "fingerprint_schema": "validation-v1",
        "build": build,
        "tests": {
            "adapter": bundle.tests.adapter,
            "command": list(bundle.tests.command),
            "timeout_seconds": bundle.tests.timeout_seconds,
            "fail_to_pass": list(bundle.tests.fail_to_pass),
            "pass_to_pass": list(bundle.tests.pass_to_pass),
        },
        "patches": {
            "hidden_tests_sha256": sha256_file(bundle.patches.hidden_tests),
            "golden_sha256": sha256_file(bundle.patches.golden),
        },
    }
    validation = _canonical_digest(validation_payload)

    run_payload = {
        "fingerprint_schema": "run-v2",
        "validation": validation,
        "description_sha256": sha256_file(bundle.description),
        "solver_redaction_sha256": (
            sha256_file(bundle.patches.solver_redaction)
            if bundle.patches.solver_redaction is not None
            else None
        ),
        "visible_test_command": list(bundle.solver.visible_test_command),
        "allowed_commands": list(bundle.solver.allowed_commands),
    }
    run = _canonical_digest(run_payload)
    return Fingerprints(build=build, validation=validation, run=run)
