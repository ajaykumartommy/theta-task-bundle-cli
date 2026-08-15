import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from task_runner.commands import run_bundle
from task_runner.config import load_bundle
from task_runner.errors import PatchApplicationError
from task_runner.fingerprint import sha256_file
from task_runner.grading import grade_frozen_patch
from task_runner.initialize import Baseline, InitializedTask
from task_runner.solver import FrozenPatch, SolverResult
from task_runner.state import StateLayout
from task_runner.validate import ValidationResult


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class GradingTest(unittest.TestCase):
    def test_rejects_a_patch_changed_after_freezing_before_any_grading(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            patch_path = root / "solver.patch"
            patch_path.write_text("changed after freeze\n", encoding="utf-8")
            frozen = FrozenPatch(
                path=patch_path,
                sha256="0" * 64,
                size_bytes=1,
                changed_paths=("calculator.py",),
            )
            initialized = InitializedTask(
                baseline=Baseline(path=root, commit="a" * 40, reused=True),
                image_tag="example:test",
                image_id="sha256:test",
                image_reused=True,
                build_result=None,
            )

            with self.assertRaisesRegex(PatchApplicationError, "changed before grading"):
                grade_frozen_patch(
                    bundle=load_bundle(PROJECT_ROOT / "examples" / "calculator-task"),
                    initialized=initialized,
                    frozen_patch=frozen,
                    state=StateLayout.from_path(root / "state"),
                    artifact_directory=root / "artifacts",
                )

    def test_conflicting_frozen_patch_is_rejected_before_any_grading(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline_path = root / "baseline"
            baseline_path.mkdir()
            (baseline_path / "calculator.py").write_text(
                "def add(left, right):\n    return left + right\n",
                encoding="utf-8",
            )
            subprocess.run(
                ("git", "init", "--quiet", "--initial-branch=main"),
                cwd=baseline_path,
                check=True,
            )
            subprocess.run(
                ("git", "add", "calculator.py"),
                cwd=baseline_path,
                check=True,
            )
            subprocess.run(
                (
                    "git",
                    "-c",
                    "user.name=Task Runner Test",
                    "-c",
                    "user.email=test@localhost",
                    "-c",
                    "commit.gpgSign=false",
                    "commit",
                    "--quiet",
                    "--no-gpg-sign",
                    "--message=baseline",
                ),
                cwd=baseline_path,
                check=True,
            )
            commit = subprocess.run(
                ("git", "rev-parse", "HEAD"),
                cwd=baseline_path,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()

            patch_path = root / "conflicting.patch"
            patch_path.write_text(
                "diff --git a/calculator.py b/calculator.py\n"
                "--- a/calculator.py\n"
                "+++ b/calculator.py\n"
                "@@ -1,2 +1,2 @@\n"
                " def add(left, right):\n"
                "-    return left - right\n"
                "+    return left * right\n",
                encoding="utf-8",
            )
            frozen = FrozenPatch(
                path=patch_path,
                sha256=sha256_file(patch_path),
                size_bytes=patch_path.stat().st_size,
                changed_paths=("calculator.py",),
            )
            initialized = InitializedTask(
                baseline=Baseline(path=baseline_path, commit=commit, reused=True),
                image_tag="example:test",
                image_id="sha256:test",
                image_reused=True,
                build_result=None,
            )
            valid = ValidationResult(
                valid=True,
                reused=True,
                results=(),
                problems=(),
                artifacts=(),
                marker_path=None,
            )
            solver_result = SolverResult(
                kind="patch",
                steps=1,
                duration_ms=1,
                detail="produced conflicting frozen patch",
            )
            state_path = root / "state"

            with (
                patch("task_runner.commands.initialize_task", return_value=initialized),
                patch("task_runner.commands.validate_task", return_value=valid),
                patch(
                    "task_runner.commands.prepare_solver_workspace",
                    return_value=object(),
                ),
                patch("task_runner.commands.verify_selected_tests_hidden"),
                patch(
                    "task_runner.commands.solve_with_patch",
                    return_value=solver_result,
                ),
                patch(
                    "task_runner.commands.capture_frozen_patch",
                    return_value=frozen,
                ),
                patch("task_runner.grading.run_test_phase") as run_tests,
            ):
                with self.assertRaises(PatchApplicationError) as captured:
                    run_bundle(
                        PROJECT_ROOT / "examples" / "calculator-task",
                        state_path,
                        solver_kind="patch",
                        solver_patch=patch_path,
                        openai_model="unused",
                        agent_max_steps=5,
                        agent_timeout_seconds=60,
                    )

            self.assertEqual(captured.exception.code, "solver_patch_rejected")
            self.assertIn("check frozen solver patch", str(captured.exception))
            run_tests.assert_not_called()
            with sqlite3.connect(state_path / "state.db") as connection:
                command_id, status, error_code = connection.execute(
                    "SELECT id, status, error_code FROM commands "
                    "ORDER BY started_at DESC LIMIT 1"
                ).fetchone()
                grading_results = connection.execute(
                    "SELECT COUNT(*) FROM test_results "
                    "WHERE command_id = ? AND phase = 'grading'",
                    (command_id,),
                ).fetchone()[0]

            self.assertEqual(status, "failed")
            self.assertEqual(error_code, "solver_patch_rejected")
            self.assertEqual(grading_results, 0)


if __name__ == "__main__":
    unittest.main()
