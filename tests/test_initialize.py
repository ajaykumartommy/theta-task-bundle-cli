import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from task_runner.config import load_bundle
from task_runner.fingerprint import compute_fingerprints
from task_runner.initialize import prepare_baseline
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


if __name__ == "__main__":
    unittest.main()
