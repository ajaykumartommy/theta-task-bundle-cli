import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from task_runner.container import run_in_container
from task_runner.process import ProcessResult


def result(argv, *, exit_code=0, timed_out=False, stderr=""):
    return ProcessResult(
        argv=argv,
        exit_code=exit_code,
        stdout="",
        stderr=stderr,
        duration_ms=5,
        timed_out=timed_out,
    )


class ContainerTest(unittest.TestCase):
    def test_timeout_is_followed_by_forced_removal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls = []

            def fake_run(argv, **kwargs):
                calls.append((tuple(argv), kwargs))
                if argv[:3] == ("docker", "run", "--name"):
                    return result(tuple(argv), exit_code=None, timed_out=True)
                return result(tuple(argv))

            with patch("task_runner.container.run_process", side_effect=fake_run):
                container = run_in_container(
                    image="example:test",
                    workspace=root,
                    workdir="/workspace",
                    report_directory=root / "reports",
                    argv=("python", "-m", "pytest"),
                    timeout_seconds=1,
                )

        self.assertTrue(container.process.timed_out)
        self.assertEqual(calls[1][0][:3], ("docker", "rm", "--force"))
        run_argv = calls[0][0]
        self.assertIn("none", run_argv)
        self.assertIn("no-new-privileges", run_argv)
        self.assertEqual(run_argv[-3:], ("python", "-m", "pytest"))


if __name__ == "__main__":
    unittest.main()
