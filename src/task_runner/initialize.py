"""Sanitized baseline preparation and content-addressed Docker image builds."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional
from urllib.parse import urlparse

from task_runner.config import BundleConfig
from task_runner.container import run_in_container
from task_runner.errors import InitializationError
from task_runner.fingerprint import Fingerprints
from task_runner.process import ProcessResult, require_success, run_process
from task_runner.state import StateLayout


EventCallback = Callable[[str, str, Optional[Dict[str, object]]], None]
BUILD_LABEL = "io.theta.task.build-fingerprint"


@dataclass(frozen=True)
class Baseline:
    path: Path
    commit: str
    reused: bool


@dataclass(frozen=True)
class InitializedTask:
    baseline: Baseline
    image_tag: str
    image_id: str
    image_reused: bool
    build_result: Optional[ProcessResult]


def _copy_public_tree(source: Path, destination: Path) -> None:
    def ignore(directory: str, names):
        del directory
        return {name for name in names if name == ".git"}

    shutil.copytree(source, destination, symlinks=True, ignore=ignore)


def _git(argv, *, cwd: Path, timeout_seconds: int = 120) -> ProcessResult:
    return require_success(
        run_process(("git",) + tuple(argv), cwd=cwd, timeout_seconds=timeout_seconds),
        "git " + " ".join(argv),
    )


def _acquire_source(bundle: BundleConfig, destination: Path) -> None:
    repository = bundle.repository
    if repository.kind == "local":
        assert repository.path is not None
        _copy_public_tree(repository.path, destination)
        return

    assert repository.url is not None
    assert repository.commit is not None
    parsed = urlparse(repository.url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise InitializationError("git repository URL must use HTTPS")

    acquisition_parent = destination.parent / "acquisition"
    acquisition_parent.mkdir(parents=True, exist_ok=False)
    _git(("init", "--initial-branch=acquisition"), cwd=acquisition_parent)
    _git(("remote", "add", "origin", repository.url), cwd=acquisition_parent)
    _git(
        ("fetch", "--depth=1", "--no-tags", "origin", repository.commit),
        cwd=acquisition_parent,
        timeout_seconds=600,
    )
    _git(("checkout", "--detach", "FETCH_HEAD"), cwd=acquisition_parent)
    _copy_public_tree(acquisition_parent, destination)
    shutil.rmtree(acquisition_parent)


def _create_single_commit_repository(path: Path) -> str:
    _git(("init", "--initial-branch=baseline"), cwd=path)
    _git(("add", "--all", "--force", "."), cwd=path)
    _git(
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
            "baseline snapshot",
        ),
        cwd=path,
    )
    commit = _git(("rev-parse", "HEAD"), cwd=path).stdout.strip()
    if len(commit) != 40:
        raise InitializationError("failed to resolve synthetic baseline commit")
    if _git(("remote",), cwd=path).stdout.strip():
        raise InitializationError("sanitized baseline unexpectedly contains a Git remote")
    return commit


def _baseline_is_reusable(build_dir: Path, build_fingerprint: str) -> Optional[Baseline]:
    marker = build_dir / "baseline.json"
    baseline_dir = build_dir / "baseline"
    if not marker.is_file() or not (baseline_dir / ".git").is_dir():
        return None
    try:
        metadata = json.loads(marker.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if metadata.get("build_fingerprint") != build_fingerprint:
        return None
    commit = _git(("rev-parse", "HEAD"), cwd=baseline_dir).stdout.strip()
    status = _git(("status", "--porcelain", "--untracked-files=all"), cwd=baseline_dir)
    if status.stdout.strip() or commit != metadata.get("commit"):
        return None
    return Baseline(path=baseline_dir, commit=commit, reused=True)


def prepare_baseline(
    bundle: BundleConfig,
    fingerprints: Fingerprints,
    state: StateLayout,
) -> Baseline:
    build_dir = state.task_build(bundle.task_id, fingerprints.build)
    reusable = _baseline_is_reusable(build_dir, fingerprints.build)
    if reusable is not None:
        return reusable

    build_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(
        tempfile.mkdtemp(prefix="baseline-", dir=str(build_dir.parent))
    ).resolve()
    try:
        baseline_dir = staging / "baseline"
        _acquire_source(bundle, baseline_dir)
        commit = _create_single_commit_repository(baseline_dir)
        (staging / "baseline.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "task_id": bundle.task_id,
                    "build_fingerprint": fingerprints.build,
                    "commit": commit,
                    "source_kind": bundle.repository.kind,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        if build_dir.exists():
            shutil.rmtree(build_dir)
        os.replace(staging, build_dir)
        return Baseline(path=build_dir / "baseline", commit=commit, reused=False)
    except BaseException:
        if staging.exists():
            shutil.rmtree(staging)
        raise


def image_tag(task_id: str, build_fingerprint: str) -> str:
    return f"theta-task-{task_id}:{build_fingerprint[:16]}"


def _inspect_image(tag: str, build_fingerprint: str) -> Optional[str]:
    result = run_process(
        ("docker", "image", "inspect", tag, "--format", "{{json .}}"),
        timeout_seconds=30,
    )
    if result.exit_code != 0 or result.timed_out:
        return None
    try:
        image = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    labels = image.get("Config", {}).get("Labels") or {}
    if labels.get(BUILD_LABEL) != build_fingerprint:
        return None
    image_id = image.get("Id")
    return image_id if isinstance(image_id, str) and image_id else None


def ensure_image(
    bundle: BundleConfig,
    fingerprints: Fingerprints,
    baseline: Baseline,
    state: StateLayout,
) -> InitializedTask:
    tag = image_tag(bundle.task_id, fingerprints.build)
    existing_id = _inspect_image(tag, fingerprints.build)
    if existing_id is not None:
        return InitializedTask(
            baseline=baseline,
            image_tag=tag,
            image_id=existing_id,
            image_reused=True,
            build_result=None,
        )

    state.temporary.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="docker-context-",
        dir=str(state.temporary),
    ) as temporary:
        context = Path(temporary) / "context"
        _copy_public_tree(baseline.path, context)
        dockerfile_name = ".theta-task.Dockerfile"
        shutil.copy2(bundle.environment.dockerfile, context / dockerfile_name)
        result = run_process(
            (
                "docker",
                "build",
                "--label",
                f"{BUILD_LABEL}={fingerprints.build}",
                "--tag",
                tag,
                "--file",
                dockerfile_name,
                ".",
            ),
            cwd=context,
            timeout_seconds=1200,
        )
        require_success(result, "docker image build")

    image_id = _inspect_image(tag, fingerprints.build)
    if image_id is None:
        raise InitializationError("built image is missing its expected fingerprint label")
    return InitializedTask(
        baseline=baseline,
        image_tag=tag,
        image_id=image_id,
        image_reused=False,
        build_result=result,
    )


SMOKE_CHECK_TIMEOUT_SECONDS = 60


def run_smoke_check(
    bundle: BundleConfig,
    initialized: InitializedTask,
    state: StateLayout,
) -> str:
    """Prove the image can execute the configured test tool.

    A build can complete even when the environment is unusable (for example a
    missing interpreter or broken dependency layer). Running the test
    executable's version probe inside the image catches that class of failure
    at initialization time instead of during validation.
    """

    argv = tuple(
        argument
        for argument in bundle.tests.command
        if "{selector}" not in argument and "{report}" not in argument
    ) + ("--version",)
    state.temporary.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="smoke-",
        dir=str(state.temporary),
    ) as temporary:
        container = run_in_container(
            image=initialized.image_tag,
            workspace=initialized.baseline.path,
            workdir=bundle.environment.workdir,
            report_directory=Path(temporary) / "results",
            argv=argv,
            timeout_seconds=SMOKE_CHECK_TIMEOUT_SECONDS,
            workspace_readonly=True,
        )
    process = container.process
    if process.timed_out or process.exit_code != 0:
        detail = (process.stderr.strip() or process.stdout.strip() or "no output")[
            -1000:
        ]
        raise InitializationError(
            "built image failed its smoke check"
            f" ({' '.join(argv)}): {detail}"
        )
    return (process.stdout.strip() or process.stderr.strip())[:200]


def initialize_task(
    bundle: BundleConfig,
    fingerprints: Fingerprints,
    state: StateLayout,
    event: EventCallback,
) -> InitializedTask:
    event("source", "preparing sanitized single-commit baseline", None)
    baseline = prepare_baseline(bundle, fingerprints, state)
    event(
        "source",
        "sanitized baseline ready",
        {"commit": baseline.commit, "reused": baseline.reused},
    )
    event("image", "ensuring content-addressed Docker image", None)
    initialized = ensure_image(bundle, fingerprints, baseline, state)
    event(
        "image",
        "Docker image ready",
        {
            "tag": initialized.image_tag,
            "id": initialized.image_id,
            "reused": initialized.image_reused,
        },
    )
    event(
        "image",
        "running image smoke check",
        {"reused": initialized.image_reused},
    )
    version = run_smoke_check(bundle, initialized, state)
    event("image", "smoke check passed", {"tool_version": version})
    return initialized
