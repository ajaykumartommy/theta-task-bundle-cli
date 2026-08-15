"""Opt-in Docker lifecycle checks: THETA_RUN_DOCKER_TESTS=1 runs these tests."""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from task_runner.commands import run_bundle, validate_bundle
from task_runner.errors import ValidationError


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_BUNDLE = PROJECT_ROOT / "examples" / "calculator-task"
DOCKER_TESTS_ENABLED = os.environ.get("THETA_RUN_DOCKER_TESTS") == "1"


@unittest.skipUnless(DOCKER_TESTS_ENABLED, "set THETA_RUN_DOCKER_TESTS=1")
class DockerLifecycleTest(unittest.TestCase):
    def test_full_patch_solver_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            report = run_bundle(
                EXAMPLE_BUNDLE,
                Path(temporary) / "state",
                solver_kind="patch",
                solver_patch=EXAMPLE_BUNDLE / "golden" / "solution.patch",
                openai_model="unused",
                agent_max_steps=5,
                agent_timeout_seconds=60,
                reuse_validation=False,
            )

        self.assertTrue(report["baseline_validation"]["valid"])
        self.assertTrue(report["evaluation"]["solved"])
        self.assertEqual(
            {item["outcome"] for item in report["evaluation"]["test_results"]},
            {"pass"},
        )

    def test_missing_selector_is_not_an_expected_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = root / "bundle"
            shutil.copytree(EXAMPLE_BUNDLE, bundle)
            config_path = bundle / "task.json"
            config = json.loads(config_path.read_text(encoding="utf-8"))
            missing = "tests/test_hidden.py::test_does_not_exist"
            config["tests"]["fail_to_pass"][0] = missing
            config_path.write_text(json.dumps(config), encoding="utf-8")
            state = root / "state"

            with self.assertRaises(ValidationError):
                validate_bundle(bundle, state, reuse=False)

            with sqlite3.connect(state / "state.db") as connection:
                outcomes = {
                    row[0]
                    for row in connection.execute(
                        "SELECT outcome FROM test_results WHERE selector = ?",
                        (missing,),
                    )
                }

        self.assertEqual(outcomes, {"not_collected"})
        leftover = subprocess.run(
            (
                "docker",
                "ps",
                "--all",
                "--quiet",
                "--filter",
                "name=theta-eval-",
            ),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        self.assertEqual(leftover, "")


if __name__ == "__main__":
    unittest.main()
