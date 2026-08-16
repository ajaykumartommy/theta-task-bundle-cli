import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from task_runner.config import load_bundle
from task_runner.container import ContainerResult
from task_runner.errors import InitializationError
from task_runner.fingerprint import compute_fingerprints
from task_runner.initialize import (
    Baseline,
    InitializedTask,
    initialize_task,
    prepare_baseline,
)
from task_runner.process import ProcessResult
from task_runner.solver import prepare_solver_workspace
from task_runner.state import StateLayout


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_BUNDLE = PROJECT_ROOT / "examples" / "calculator-task"


def git(repository: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ("git", "-C", str(repository), *arguments),
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


class BaselineInitializationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bundle_root = self.root / "bundle"
        shutil.copytree(EXAMPLE_BUNDLE, self.bundle_root)

    def add_solution_to_upstream_history(self) -> None:
        repository = self.bundle_root / "repository"
        git(repository, "init", "--initial-branch=main")
        git(repository, "config", "user.name", "Test User")
        git(repository, "config", "user.email", "test@example.com")
        git(repository, "add", ".")
        git(repository, "commit", "-m", "baseline")
        baseline_commit = git(repository, "rev-parse", "HEAD")

        calculator = repository / "calculator.py"
        calculator.write_text(
            calculator.read_text(encoding="utf-8").replace("a * b", "a + b"),
            encoding="utf-8",
        )
        git(repository, "add", "calculator.py")
        git(repository, "commit", "-m", "secret solution")
        git(repository, "checkout", "--detach", baseline_commit)

    def test_sanitizes_upstream_history_and_reuses_clean_baseline(self) -> None:
        self.add_solution_to_upstream_history()
        bundle = load_bundle(self.bundle_root)
        fingerprints = compute_fingerprints(bundle)
        state = StateLayout.from_path(self.root / "state")

        first = prepare_baseline(bundle, fingerprints, state)
        second = prepare_baseline(bundle, fingerprints, state)

        self.assertFalse(first.reused)
        self.assertTrue(second.reused)
        self.assertEqual(git(first.path, "rev-list", "--all", "--count"), "1")
        self.assertEqual(git(first.path, "remote"), "")
        self.assertIn("return a * b", (first.path / "calculator.py").read_text())
        marker = json.loads(
            (first.path.parent / "baseline.json").read_text(encoding="utf-8")
        )
        self.assertEqual(marker["build_fingerprint"], fingerprints.build)

        solver_root = self.root / "solver"
        solver_root.mkdir()
        solver = prepare_solver_workspace(first, solver_root)
        self.assertFalse((solver.path / ".git").exists())
        self.assertFalse((solver.path / "tests" / "test_hidden.py").exists())
        self.assertFalse((solver.path / "solution.patch").exists())
        self.assertFalse((solver.path / "task.json").exists())
        self.assertFalse((solver.path / "description.md").exists())
        self.assertFalse(solver.git_directory.is_relative_to(solver.path))


def _smoke_process(*, exit_code=0, stdout="pytest 8.3.5", timed_out=False):
    return ProcessResult(
        argv=("docker", "run"),
        exit_code=exit_code,
        stdout=stdout,
        stderr="",
        duration_ms=25,
        timed_out=timed_out,
    )


class InitSmokeCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bundle = load_bundle(EXAMPLE_BUNDLE)
        self.state = StateLayout.from_path(self.root / "state")
        self.events = []

    def event(self, phase, message, data) -> None:
        self.events.append((phase, message, data))

    def _initialized(self, *, image_reused: bool) -> InitializedTask:
        return InitializedTask(
            baseline=Baseline(path=self.root, commit="a" * 40, reused=True),
            image_tag="theta-task-example:test",
            image_id="sha256:test",
            image_reused=image_reused,
            build_result=None,
        )

    def test_fresh_build_runs_version_probe_inside_the_image(self) -> None:
        initialized = self._initialized(image_reused=False)
        with (
            patch("task_runner.initialize.prepare_baseline"),
            patch("task_runner.initialize.ensure_image", return_value=initialized),
            patch(
                "task_runner.initialize.run_in_container",
                return_value=ContainerResult(name="smoke", process=_smoke_process()),
            ) as container,
        ):
            result = initialize_task(self.bundle, Mock(), self.state, self.event)

        self.assertIs(result, initialized)
        kwargs = container.call_args.kwargs
        self.assertEqual(
            kwargs["argv"],
            ("python", "-m", "pytest", "-q", "--version"),
        )
        self.assertEqual(kwargs["image"], "theta-task-example:test")
        self.assertTrue(kwargs["workspace_readonly"])
        messages = [message for _, message, _ in self.events]
        self.assertIn("smoke check passed", messages)
        passed = next(
            data for _, message, data in self.events if message == "smoke check passed"
        )
        self.assertEqual(passed, {"tool_version": "pytest 8.3.5"})

    def test_reused_image_is_still_smoke_checked(self) -> None:
        initialized = self._initialized(image_reused=True)
        with (
            patch("task_runner.initialize.prepare_baseline"),
            patch("task_runner.initialize.ensure_image", return_value=initialized),
            patch(
                "task_runner.initialize.run_in_container",
                return_value=ContainerResult(name="smoke", process=_smoke_process()),
            ) as container,
        ):
            initialize_task(self.bundle, Mock(), self.state, self.event)

        container.assert_called_once()
        started = next(
            data
            for _, message, data in self.events
            if message == "running image smoke check"
        )
        self.assertEqual(started, {"reused": True})

    def test_broken_image_fails_initialization_with_diagnostic(self) -> None:
        initialized = self._initialized(image_reused=True)
        failing = _smoke_process(exit_code=127, stdout="python: not found")
        with (
            patch("task_runner.initialize.prepare_baseline"),
            patch("task_runner.initialize.ensure_image", return_value=initialized),
            patch(
                "task_runner.initialize.run_in_container",
                return_value=ContainerResult(name="smoke", process=failing),
            ),
        ):
            with self.assertRaisesRegex(
                InitializationError, "smoke check.*python: not found"
            ):
                initialize_task(self.bundle, Mock(), self.state, self.event)


if __name__ == "__main__":
    unittest.main()
