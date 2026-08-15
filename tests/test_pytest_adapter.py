import tempfile
import unittest
from pathlib import Path

from task_runner.models import TestOutcome
from task_runner.process import ProcessResult
from task_runner.pytest_adapter import classify_pytest_result


def process(*, exit_code=0, stdout="", stderr="", timed_out=False):
    return ProcessResult(
        argv=("pytest",),
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        duration_ms=12,
        timed_out=timed_out,
    )


class PytestAdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.report = Path(self.temporary.name) / "report.xml"

    def classify(self, result):
        return classify_pytest_result(
            phase="baseline",
            bucket="fail_to_pass",
            selector="tests/test_target.py::test_target",
            process=result,
            report_path=self.report,
        )

    def write_report(self, testcase: str, *, tests: int = 1) -> None:
        self.report.write_text(
            f'<testsuites><testsuite tests="{tests}">{testcase}</testsuite></testsuites>',
            encoding="utf-8",
        )

    def test_classifies_pass(self) -> None:
        self.write_report('<testcase classname="target" name="test_target"/>')
        self.assertEqual(self.classify(process()).outcome, TestOutcome.PASS)

    def test_classifies_assertion_failure(self) -> None:
        self.write_report(
            '<testcase classname="target" name="test_target">'
            '<failure message="assert 2 == 3">trace</failure></testcase>'
        )
        result = self.classify(process(exit_code=1))
        self.assertEqual(result.outcome, TestOutcome.ASSERTION_FAILURE)
        self.assertIn("assert 2 == 3", result.detail)

    def test_classifies_skip(self) -> None:
        self.write_report(
            '<testcase classname="target" name="test_target">'
            '<skipped message="not available"/></testcase>'
        )
        self.assertEqual(self.classify(process()).outcome, TestOutcome.SKIPPED)

    def test_classifies_missing_selector(self) -> None:
        self.write_report("", tests=0)
        result = self.classify(process(exit_code=4, stderr="not found: test_target"))
        self.assertEqual(result.outcome, TestOutcome.NOT_COLLECTED)

    def test_classifies_collection_error(self) -> None:
        self.write_report("", tests=0)
        result = self.classify(process(exit_code=2, stderr="ERROR collecting test_target.py"))
        self.assertEqual(result.outcome, TestOutcome.COLLECTION_ERROR)

    def test_classifies_setup_error(self) -> None:
        self.write_report(
            '<testcase classname="target" name="test_target">'
            '<error message="failed on setup with RuntimeError">trace</error></testcase>'
        )
        self.assertEqual(
            self.classify(process(exit_code=1)).outcome,
            TestOutcome.SETUP_ERROR,
        )

    def test_classifies_timeout_even_without_report(self) -> None:
        result = self.classify(process(exit_code=None, timed_out=True))
        self.assertEqual(result.outcome, TestOutcome.TIMEOUT)
        self.assertIsNone(result.exit_code)

    def test_missing_report_is_infrastructure_error(self) -> None:
        result = self.classify(process(exit_code=125, stderr="Docker unavailable"))
        self.assertEqual(result.outcome, TestOutcome.INFRASTRUCTURE_ERROR)

    def test_nonzero_exit_with_passing_xml_is_infrastructure_error(self) -> None:
        self.write_report('<testcase classname="target" name="test_target"/>')
        result = self.classify(process(exit_code=3, stderr="pytest internal error"))
        self.assertEqual(result.outcome, TestOutcome.INFRASTRUCTURE_ERROR)


if __name__ == "__main__":
    unittest.main()
