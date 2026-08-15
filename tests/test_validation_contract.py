import unittest
from pathlib import Path

from task_runner.config import load_bundle
from task_runner.models import TestOutcome, TestResult
from task_runner.validate import _contract_problems


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def result(phase, bucket, selector, outcome):
    return TestResult(
        phase=phase,
        bucket=bucket,
        selector=selector,
        outcome=outcome,
        duration_ms=1,
        exit_code=0,
    )


class ValidationContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.bundle = load_bundle(PROJECT_ROOT / "examples" / "calculator-task")

    def complete_results(self):
        values = []
        for phase in ("baseline", "golden"):
            for selector in self.bundle.tests.fail_to_pass:
                outcome = (
                    TestOutcome.ASSERTION_FAILURE
                    if phase == "baseline"
                    else TestOutcome.PASS
                )
                values.append(result(phase, "fail_to_pass", selector, outcome))
            for selector in self.bundle.tests.pass_to_pass:
                values.append(result(phase, "pass_to_pass", selector, TestOutcome.PASS))
        return values

    def test_accepts_only_the_complete_expected_matrix(self) -> None:
        self.assertEqual(_contract_problems(self.bundle, self.complete_results()), ())

    def test_rejects_an_empty_or_partial_cached_result_set(self) -> None:
        self.assertTrue(_contract_problems(self.bundle, []))
        self.assertTrue(_contract_problems(self.bundle, self.complete_results()[:-1]))

    def test_rejects_a_missing_selector_disguised_as_expected_failure(self) -> None:
        values = self.complete_results()
        values[0] = result(
            values[0].phase,
            values[0].bucket,
            values[0].selector,
            TestOutcome.NOT_COLLECTED,
        )
        problems = _contract_problems(self.bundle, values)
        self.assertTrue(any("not_collected" in problem for problem in problems))


if __name__ == "__main__":
    unittest.main()
