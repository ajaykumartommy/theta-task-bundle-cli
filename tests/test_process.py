import sys
import unittest

from task_runner.errors import ProcessExecutionError
from task_runner.process import run_process


class ProcessTest(unittest.TestCase):
    def test_captures_output_without_a_shell(self) -> None:
        result = run_process(
            (sys.executable, "-c", "print('safe output')"),
            timeout_seconds=2,
        )

        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stdout.strip(), "safe output")
        self.assertFalse(result.timed_out)

    def test_timeout_kills_the_process_group(self) -> None:
        result = run_process(
            (sys.executable, "-c", "import time; time.sleep(5)"),
            timeout_seconds=0.05,
        )

        self.assertIsNone(result.exit_code)
        self.assertTrue(result.timed_out)
        self.assertLess(result.duration_ms, 2000)

    def test_missing_executable_has_a_stable_domain_error(self) -> None:
        with self.assertRaisesRegex(ProcessExecutionError, "could not start"):
            run_process(
                ("theta-definitely-not-an-installed-command",),
                timeout_seconds=1,
            )


if __name__ == "__main__":
    unittest.main()
