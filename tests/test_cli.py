import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from task_runner.cli import LOG_CONTENT_LIMIT_BYTES, main
from task_runner.database import Database
from task_runner.fingerprint import sha256_file


class CliSmokeTest(unittest.TestCase):
    def test_empty_invocation_prints_help(self) -> None:
        output = io.StringIO()

        with redirect_stdout(output):
            exit_code = main([])

        self.assertEqual(exit_code, 0)
        self.assertIn("coding-agent task bundles", output.getvalue())

    def test_show_with_logs_loads_only_verified_text_logs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database_path = root / "state.db"
            stdout_path = root / "commands" / "stdout.log"
            stdout_path.parent.mkdir(parents=True)
            stdout_path.write_text("container output\n", encoding="utf-8")
            report_path = root / "commands" / "report.json"
            report_path.write_text("{}\n", encoding="utf-8")
            database = Database(database_path)
            with database.command(
                task_id="calculator-addition",
                kind="run",
                bundle_fingerprint="abc123",
            ) as command:
                command.artifact(
                    kind="test_stdout",
                    path=str(stdout_path),
                    sha256=sha256_file(stdout_path),
                )
                command.artifact(
                    kind="report",
                    path=str(report_path),
                    sha256=sha256_file(report_path),
                )
                command.succeed({"solved": True})
                command_id = command.id

            output = io.StringIO()
            with redirect_stdout(output):
                exit_code = main(
                    [
                        "show",
                        command_id,
                        "--database",
                        str(database_path),
                        "--with-logs",
                    ]
                )

        record = json.loads(output.getvalue())
        self.assertEqual(exit_code, 0)
        self.assertEqual(len(record["logs"]), 1)
        self.assertEqual(record["logs"][0]["kind"], "test_stdout")
        self.assertEqual(record["logs"][0]["content"], "container output\n")
        self.assertEqual(record["logs"][0]["status"], "ok")
        self.assertFalse(record["logs"][0]["truncated"])

    def test_show_with_logs_reports_digest_mismatch_without_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database_path = root / "state.db"
            log_path = root / "stderr.log"
            log_path.write_text("changed", encoding="utf-8")
            database = Database(database_path)
            with database.command(
                task_id="calculator-addition",
                kind="validate",
                bundle_fingerprint="abc123",
            ) as command:
                command.artifact(
                    kind="test_stderr",
                    path=str(log_path),
                    sha256="0" * 64,
                )
                command.succeed({"valid": True})
                command_id = command.id

            output = io.StringIO()
            with redirect_stdout(output):
                exit_code = main(
                    [
                        "show",
                        command_id,
                        "--database",
                        str(database_path),
                        "--with-logs",
                    ]
                )

        log = json.loads(output.getvalue())["logs"][0]
        self.assertEqual(exit_code, 0)
        self.assertEqual(log["status"], "digest_mismatch")
        self.assertNotIn("content", log)

    def test_show_with_logs_truncates_large_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database_path = root / "state.db"
            log_path = root / "stdout.log"
            log_path.write_bytes(b"x" * (LOG_CONTENT_LIMIT_BYTES + 1))
            database = Database(database_path)
            with database.command(
                task_id="calculator-addition",
                kind="init",
                bundle_fingerprint="abc123",
            ) as command:
                command.artifact(
                    kind="docker_build_stdout",
                    path=str(log_path),
                    sha256=sha256_file(log_path),
                )
                command.succeed()
                command_id = command.id

            output = io.StringIO()
            with redirect_stdout(output):
                exit_code = main(
                    [
                        "show",
                        command_id,
                        "--database",
                        str(database_path),
                        "--with-logs",
                    ]
                )

        log = json.loads(output.getvalue())["logs"][0]
        self.assertEqual(exit_code, 0)
        self.assertEqual(len(log["content"]), LOG_CONTENT_LIMIT_BYTES)
        self.assertTrue(log["truncated"])


if __name__ == "__main__":
    unittest.main()
