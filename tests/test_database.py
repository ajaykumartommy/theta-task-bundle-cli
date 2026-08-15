import tempfile
import unittest
from pathlib import Path

from task_runner.database import Database
from task_runner.models import TestOutcome, TestResult


class DatabaseTest(unittest.TestCase):
    def database(self) -> Database:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        return Database(Path(temporary.name) / "state.db")

    def test_successful_command_preserves_structured_records(self) -> None:
        database = self.database()

        with database.command(
            task_id="calculator-addition",
            kind="validate",
            bundle_fingerprint="abc123",
        ) as command:
            command.event(phase="baseline", message="validation started")
            command.artifact(kind="report", path="report.json", sha256="deadbeef")
            command.test_result(
                TestResult(
                    phase="baseline",
                    bucket="pass_to_pass",
                    selector="tests/test_hidden.py::test_zero",
                    outcome=TestOutcome.PASS,
                    duration_ms=12,
                    exit_code=0,
                )
            )
            command.succeed({"valid": True})
            command_id = command.command_id

        assert command_id is not None
        record = database.get_command(command_id)
        assert record is not None
        self.assertEqual(record["status"], "succeeded")
        self.assertEqual(record["summary"], {"valid": True})
        self.assertEqual(record["events"][0]["phase"], "baseline")
        self.assertEqual(record["artifacts"][0]["sha256"], "deadbeef")
        self.assertEqual(record["test_results"][0]["outcome"], "pass")

    def test_exception_finalizes_command_as_failed(self) -> None:
        database = self.database()
        command_id = None

        with self.assertRaisesRegex(RuntimeError, "boom"):
            with database.command(
                task_id="calculator-addition",
                kind="run",
                bundle_fingerprint="abc123",
            ) as command:
                command_id = command.command_id
                raise RuntimeError("boom")

        assert command_id is not None
        record = database.get_command(command_id)
        assert record is not None
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["error_code"], "unexpected_error")
        self.assertEqual(record["error_message"], "boom")


if __name__ == "__main__":
    unittest.main()

