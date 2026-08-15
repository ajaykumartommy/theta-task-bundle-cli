import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from task_runner.commands import run_bundle
from task_runner.errors import SolverError, ValidationError
from task_runner.initialize import Baseline, InitializedTask
from task_runner.validate import ValidationResult


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_BUNDLE = PROJECT_ROOT / "examples" / "calculator-task"


class RunEnforcementTest(unittest.TestCase):
    def test_invalid_baseline_stops_before_solver_and_is_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "state"
            initialized = InitializedTask(
                baseline=Baseline(
                    path=EXAMPLE_BUNDLE / "repository",
                    commit="a" * 40,
                    reused=True,
                ),
                image_tag="example:test",
                image_id="sha256:test",
                image_reused=True,
                build_result=None,
            )
            invalid = ValidationResult(
                valid=False,
                reused=False,
                results=(),
                problems=("baseline selector was not_collected",),
                artifacts=(),
                marker_path=None,
            )
            with (
                patch("task_runner.commands.initialize_task", return_value=initialized),
                patch("task_runner.commands.validate_task", return_value=invalid),
                patch("task_runner.commands.prepare_solver_workspace") as prepare_solver,
            ):
                with self.assertRaisesRegex(ValidationError, "not_collected"):
                    run_bundle(
                        EXAMPLE_BUNDLE,
                        state,
                        solver_kind="patch",
                        solver_patch=EXAMPLE_BUNDLE / "golden" / "solution.patch",
                        openai_model="unused",
                        agent_max_steps=5,
                        agent_timeout_seconds=60,
                    )

            prepare_solver.assert_not_called()
            with sqlite3.connect(state / "state.db") as connection:
                status, error_code = connection.execute(
                    "SELECT status, error_code FROM commands ORDER BY started_at DESC LIMIT 1"
                ).fetchone()

        self.assertEqual(status, "failed")
        self.assertEqual(error_code, "validation_failed")

    def test_visible_selected_test_stops_before_solver_and_is_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "state"
            initialized = InitializedTask(
                baseline=Baseline(
                    path=EXAMPLE_BUNDLE / "repository",
                    commit="a" * 40,
                    reused=True,
                ),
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
            with (
                patch("task_runner.commands.initialize_task", return_value=initialized),
                patch("task_runner.commands.validate_task", return_value=valid),
                patch(
                    "task_runner.commands.prepare_solver_workspace",
                    return_value=object(),
                ),
                patch(
                    "task_runner.commands.verify_selected_tests_hidden",
                    side_effect=SolverError("selected test visible"),
                ) as verify_hidden,
                patch("task_runner.commands.solve_with_patch") as solve,
            ):
                with self.assertRaisesRegex(SolverError, "selected test visible"):
                    run_bundle(
                        EXAMPLE_BUNDLE,
                        state,
                        solver_kind="patch",
                        solver_patch=EXAMPLE_BUNDLE / "golden" / "solution.patch",
                        openai_model="unused",
                        agent_max_steps=5,
                        agent_timeout_seconds=60,
                    )

            verify_hidden.assert_called_once()
            solve.assert_not_called()
            with sqlite3.connect(state / "state.db") as connection:
                status, error_code = connection.execute(
                    "SELECT status, error_code FROM commands ORDER BY started_at DESC LIMIT 1"
                ).fetchone()

        self.assertEqual(status, "failed")
        self.assertEqual(error_code, "solver_failed")


if __name__ == "__main__":
    unittest.main()
