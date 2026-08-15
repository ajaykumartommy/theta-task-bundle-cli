import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from task_runner.initialize import Baseline
from task_runner.errors import SolverError
from task_runner.solver import (
    capture_frozen_patch,
    prepare_solver_workspace,
    solve_with_patch,
    verify_selected_tests_hidden,
)
from task_runner.workspace import apply_patch, clone_baseline


def git(repository: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ("git", "-C", str(repository), *arguments),
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


class SolverPatchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.baseline_path = self.root / "baseline"
        self.baseline_path.mkdir()
        (self.baseline_path / ".gitignore").write_text("*.ignored\n", encoding="utf-8")
        (self.baseline_path / "modify.txt").write_text("before\n", encoding="utf-8")
        (self.baseline_path / "delete.txt").write_text("delete me\n", encoding="utf-8")
        (self.baseline_path / "rename.txt").write_text("rename me\n", encoding="utf-8")
        git(self.baseline_path, "init", "--initial-branch=baseline")
        git(self.baseline_path, "config", "user.name", "Test User")
        git(self.baseline_path, "config", "user.email", "test@example.com")
        git(self.baseline_path, "add", ".")
        git(self.baseline_path, "commit", "-m", "baseline")
        self.baseline = Baseline(
            path=self.baseline_path,
            commit=git(self.baseline_path, "rev-parse", "HEAD"),
            reused=False,
        )

    def test_captures_added_deleted_renamed_ignored_and_binary_files(self) -> None:
        solver_root = self.root / "solver"
        solver_root.mkdir()
        solver = prepare_solver_workspace(self.baseline, solver_root)

        (solver.path / "modify.txt").write_text("after\n", encoding="utf-8")
        (solver.path / "delete.txt").unlink()
        os.rename(solver.path / "rename.txt", solver.path / "renamed.txt")
        (solver.path / "new.ignored").write_text("must survive\n", encoding="utf-8")
        (solver.path / "binary.bin").write_bytes(b"\x00\x01\xff\x10")

        frozen = capture_frozen_patch(solver, self.root / "solver.patch")
        grading = self.root / "grading"
        clone_baseline(self.baseline.path, grading)
        apply_patch(grading, frozen.path, "test solver")

        self.assertEqual((grading / "modify.txt").read_text(), "after\n")
        self.assertFalse((grading / "delete.txt").exists())
        self.assertFalse((grading / "rename.txt").exists())
        self.assertEqual((grading / "renamed.txt").read_text(), "rename me\n")
        self.assertEqual((grading / "new.ignored").read_text(), "must survive\n")
        self.assertEqual((grading / "binary.bin").read_bytes(), b"\x00\x01\xff\x10")
        self.assertNotIn(".git", frozen.changed_paths)

    def test_rejects_a_malformed_input_patch_without_editing_workspace(self) -> None:
        solver_root = self.root / "solver-invalid"
        solver_root.mkdir()
        solver = prepare_solver_workspace(self.baseline, solver_root)
        malformed = self.root / "malformed.patch"
        malformed.write_text("this is not a patch\n", encoding="utf-8")

        with self.assertRaises(SolverError):
            solve_with_patch(solver, malformed)

        self.assertEqual((solver.path / "modify.txt").read_text(), "before\n")

    def test_solver_redaction_is_invisible_and_excluded_from_frozen_patch(self) -> None:
        private_test = self.baseline_path / "private_test.py"
        private_test.write_text("secret selector\n", encoding="utf-8")
        git(self.baseline_path, "add", "private_test.py")
        git(self.baseline_path, "commit", "-m", "add selected test")
        self.baseline = Baseline(
            path=self.baseline_path,
            commit=git(self.baseline_path, "rev-parse", "HEAD"),
            reused=False,
        )
        redaction = self.root / "redaction.patch"
        redaction.write_text(
            "diff --git a/private_test.py b/private_test.py\n"
            "deleted file mode 100644\n"
            "--- a/private_test.py\n"
            "+++ /dev/null\n"
            "@@ -1 +0,0 @@\n"
            "-secret selector\n",
            encoding="utf-8",
        )
        solver_root = self.root / "solver-redacted"
        solver_root.mkdir()

        solver = prepare_solver_workspace(
            self.baseline,
            solver_root,
            redaction_patch=redaction,
        )
        self.assertFalse((solver.path / "private_test.py").exists())
        (solver.path / "modify.txt").write_text("after\n", encoding="utf-8")
        frozen = capture_frozen_patch(solver, self.root / "redacted-solver.patch")

        self.assertNotIn("private_test.py", frozen.changed_paths)
        grading = self.root / "redacted-grading"
        clone_baseline(self.baseline.path, grading)
        apply_patch(grading, frozen.path, "redacted solver")
        self.assertEqual((grading / "private_test.py").read_text(), "secret selector\n")
        self.assertEqual((grading / "modify.txt").read_text(), "after\n")

    def test_rejects_selected_grading_file_left_in_solver_workspace(self) -> None:
        selected_test = self.baseline_path / "tests" / "test_selected.py"
        selected_test.parent.mkdir()
        selected_test.write_text("def test_private(): pass\n", encoding="utf-8")
        git(self.baseline_path, "add", ".")
        git(self.baseline_path, "commit", "-m", "add selected test")
        self.baseline = Baseline(
            path=self.baseline_path,
            commit=git(self.baseline_path, "rev-parse", "HEAD"),
            reused=False,
        )
        solver_root = self.root / "solver-visible-selected"
        solver_root.mkdir()
        solver = prepare_solver_workspace(self.baseline, solver_root)

        with self.assertRaisesRegex(
            SolverError,
            "selected grading-test files remain visible",
        ):
            verify_selected_tests_hidden(
                solver,
                ("tests/test_selected.py::test_private",),
            )

    def test_accepts_selected_grading_paths_that_are_absent(self) -> None:
        solver_root = self.root / "solver-hidden-selected"
        solver_root.mkdir()
        solver = prepare_solver_workspace(self.baseline, solver_root)

        verify_selected_tests_hidden(
            solver,
            (
                "tests/test_hidden.py::test_failure",
                "tests/test_hidden.py::test_regression",
            ),
        )

    def test_rejects_non_relative_grading_selector_paths(self) -> None:
        solver_root = self.root / "solver-invalid-selector"
        solver_root.mkdir()
        solver = prepare_solver_workspace(self.baseline, solver_root)

        for selector in (
            "../secret.py::test_secret",
            "/secret.py::test_secret",
            "./tests/test_hidden.py::test_secret",
        ):
            with self.subTest(selector=selector):
                with self.assertRaisesRegex(
                    SolverError,
                    "normalized repository-relative paths",
                ):
                    verify_selected_tests_hidden(solver, (selector,))


if __name__ == "__main__":
    unittest.main()
