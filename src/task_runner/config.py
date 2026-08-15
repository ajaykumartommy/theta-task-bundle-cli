"""Strict loading for versioned task bundles."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from task_runner.errors import ConfigError


TASK_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")


@dataclass(frozen=True)
class RepositoryConfig:
    kind: str
    path: Optional[Path] = None
    url: Optional[str] = None
    commit: Optional[str] = None


@dataclass(frozen=True)
class EnvironmentConfig:
    dockerfile: Path
    workdir: str


@dataclass(frozen=True)
class TestConfig:
    adapter: str
    command: Tuple[str, ...]
    timeout_seconds: int
    fail_to_pass: Tuple[str, ...]
    pass_to_pass: Tuple[str, ...]


@dataclass(frozen=True)
class PatchConfig:
    hidden_tests: Path
    golden: Path
    solver_redaction: Optional[Path] = None


@dataclass(frozen=True)
class SolverConfig:
    visible_test_command: Tuple[str, ...]
    allowed_commands: Tuple[str, ...]


@dataclass(frozen=True)
class BundleConfig:
    root: Path
    schema_version: int
    task_id: str
    repository: RepositoryConfig
    description: Path
    environment: EnvironmentConfig
    tests: TestConfig
    patches: PatchConfig
    solver: SolverConfig


def _mapping(value: Any, context: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{context} must be a JSON object")
    return value


def _strict_keys(
    value: Mapping[str, Any],
    *,
    context: str,
    required: Sequence[str],
    optional: Sequence[str] = (),
) -> None:
    required_set = set(required)
    allowed = required_set | set(optional)
    missing = sorted(required_set - set(value))
    unknown = sorted(set(value) - allowed)
    if missing:
        raise ConfigError(f"{context} is missing required fields: {', '.join(missing)}")
    if unknown:
        raise ConfigError(f"{context} contains unknown fields: {', '.join(unknown)}")


def _string(value: Any, context: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{context} must be a non-empty string")
    return value


def _command(value: Any, context: str) -> Tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigError(f"{context} must be a non-empty JSON array")
    if any(not isinstance(item, str) or not item for item in value):
        raise ConfigError(f"{context} entries must be non-empty strings")
    return tuple(value)


def _selectors(value: Any, context: str) -> Tuple[str, ...]:
    if not isinstance(value, list):
        raise ConfigError(f"{context} must be a JSON array")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise ConfigError(f"{context} entries must be non-empty strings")
    if len(value) != len(set(value)):
        raise ConfigError(f"{context} contains duplicate selectors")
    return tuple(value)


def _grading_selectors(value: Any, context: str) -> Tuple[str, ...]:
    selectors = _selectors(value, context)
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
            raise ConfigError(
                f"{context} entries must start with normalized "
                "repository-relative paths"
            )
    return selectors


def _bundle_path(root: Path, value: Any, context: str, *, directory: bool = False) -> Path:
    relative = Path(_string(value, context))
    if relative.is_absolute():
        raise ConfigError(f"{context} must be relative to the bundle")
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ConfigError(f"{context} escapes the bundle root") from exc
    if directory and not candidate.is_dir():
        raise ConfigError(f"{context} does not identify an existing directory")
    if not directory and not candidate.is_file():
        raise ConfigError(f"{context} does not identify an existing file")
    return candidate


def _load_repository(root: Path, raw: Any) -> RepositoryConfig:
    value = _mapping(raw, "repository")
    kind = _string(value.get("type"), "repository.type")
    if kind == "local":
        _strict_keys(value, context="repository", required=("type", "path"))
        return RepositoryConfig(
            kind=kind,
            path=_bundle_path(root, value["path"], "repository.path", directory=True),
        )
    if kind == "git":
        _strict_keys(value, context="repository", required=("type", "url", "commit"))
        url = _string(value["url"], "repository.url")
        commit = _string(value["commit"], "repository.commit")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", commit):
            raise ConfigError("repository.commit must be a full 40-character Git SHA")
        return RepositoryConfig(kind=kind, url=url, commit=commit.lower())
    raise ConfigError("repository.type must be either 'local' or 'git'")


def load_bundle(bundle_path: Path) -> BundleConfig:
    root = bundle_path.expanduser().resolve()
    config_path = root / "task.json"
    if not root.is_dir():
        raise ConfigError(f"bundle directory does not exist: {root}")
    if not config_path.is_file():
        raise ConfigError(f"bundle is missing task.json: {root}")

    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"task.json is not valid JSON: {exc}") from exc

    value = _mapping(raw, "task.json")
    _strict_keys(
        value,
        context="task.json",
        required=(
            "schema_version",
            "task_id",
            "repository",
            "description",
            "environment",
            "tests",
            "patches",
            "solver",
        ),
    )

    if value["schema_version"] != 1:
        raise ConfigError("schema_version must be 1")
    task_id = _string(value["task_id"], "task_id")
    if not TASK_ID_PATTERN.fullmatch(task_id):
        raise ConfigError("task_id must contain only lowercase letters, digits, '.', '_' or '-'")

    environment_raw = _mapping(value["environment"], "environment")
    _strict_keys(
        environment_raw,
        context="environment",
        required=("dockerfile", "workdir"),
    )
    workdir = _string(environment_raw["workdir"], "environment.workdir")
    workdir_path = PurePosixPath(workdir)
    if not workdir_path.is_absolute() or ".." in workdir_path.parts:
        raise ConfigError("environment.workdir must be an absolute normalized POSIX path")

    tests_raw = _mapping(value["tests"], "tests")
    _strict_keys(
        tests_raw,
        context="tests",
        required=(
            "adapter",
            "command",
            "timeout_seconds",
            "fail_to_pass",
            "pass_to_pass",
        ),
    )
    adapter = _string(tests_raw["adapter"], "tests.adapter")
    if adapter != "pytest":
        raise ConfigError("only the 'pytest' test adapter is currently supported")
    test_command = _command(tests_raw["command"], "tests.command")
    if not any("{selector}" in argument for argument in test_command):
        raise ConfigError("tests.command must contain a {selector} placeholder")
    if not any("{report}" in argument for argument in test_command):
        raise ConfigError("tests.command must contain a {report} placeholder")
    timeout_seconds = tests_raw["timeout_seconds"]
    if not isinstance(timeout_seconds, int) or isinstance(timeout_seconds, bool):
        raise ConfigError("tests.timeout_seconds must be an integer")
    if not 1 <= timeout_seconds <= 3600:
        raise ConfigError("tests.timeout_seconds must be between 1 and 3600")
    fail_to_pass = _grading_selectors(
        tests_raw["fail_to_pass"],
        "tests.fail_to_pass",
    )
    pass_to_pass = _grading_selectors(
        tests_raw["pass_to_pass"],
        "tests.pass_to_pass",
    )
    if not fail_to_pass:
        raise ConfigError("tests.fail_to_pass must contain at least one selector")
    overlap = sorted(set(fail_to_pass) & set(pass_to_pass))
    if overlap:
        raise ConfigError(
            "selectors cannot appear in both fail_to_pass and pass_to_pass: "
            + ", ".join(overlap)
        )

    patches_raw = _mapping(value["patches"], "patches")
    _strict_keys(
        patches_raw,
        context="patches",
        required=("hidden_tests", "golden"),
        optional=("solver_redaction",),
    )

    solver_raw = _mapping(value["solver"], "solver")
    _strict_keys(
        solver_raw,
        context="solver",
        required=("visible_test_command", "allowed_commands"),
    )
    allowed_commands = _selectors(
        solver_raw["allowed_commands"],
        "solver.allowed_commands",
    )
    if not allowed_commands:
        raise ConfigError("solver.allowed_commands must contain at least one command")
    for command_name in allowed_commands:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}", command_name):
            raise ConfigError(
                "solver.allowed_commands entries must be executable names without paths"
            )
    visible_test_command = _command(
        solver_raw["visible_test_command"],
        "solver.visible_test_command",
    )
    if visible_test_command[0] not in allowed_commands:
        raise ConfigError(
            "solver.visible_test_command executable must appear in solver.allowed_commands"
        )

    return BundleConfig(
        root=root,
        schema_version=1,
        task_id=task_id,
        repository=_load_repository(root, value["repository"]),
        description=_bundle_path(root, value["description"], "description"),
        environment=EnvironmentConfig(
            dockerfile=_bundle_path(
                root,
                environment_raw["dockerfile"],
                "environment.dockerfile",
            ),
            workdir=workdir,
        ),
        tests=TestConfig(
            adapter=adapter,
            command=test_command,
            timeout_seconds=timeout_seconds,
            fail_to_pass=fail_to_pass,
            pass_to_pass=pass_to_pass,
        ),
        patches=PatchConfig(
            hidden_tests=_bundle_path(
                root,
                patches_raw["hidden_tests"],
                "patches.hidden_tests",
            ),
            golden=_bundle_path(root, patches_raw["golden"], "patches.golden"),
            solver_redaction=(
                _bundle_path(
                    root,
                    patches_raw["solver_redaction"],
                    "patches.solver_redaction",
                )
                if "solver_redaction" in patches_raw
                else None
            ),
        ),
        solver=SolverConfig(
            visible_test_command=visible_test_command,
            allowed_commands=allowed_commands,
        ),
    )
