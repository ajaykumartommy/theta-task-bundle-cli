import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from task_runner.agent_tools import AgentToolError, AgentTools
from task_runner.config import load_bundle
from task_runner.container import ContainerResult
from task_runner.initialize import Baseline, InitializedTask
from task_runner.process import ProcessResult
from task_runner.solver import SolverWorkspace


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class AgentToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "code.py").write_text("value = 1\n", encoding="utf-8")
        self.outside = self.root / "secret.txt"
        self.outside.write_text("secret\n", encoding="utf-8")
        (self.workspace / "leak").symlink_to(self.outside)
        baseline = Baseline(path=self.workspace, commit="a" * 40, reused=False)
        initialized = InitializedTask(
            baseline=baseline,
            image_tag="example:test",
            image_id="sha256:test",
            image_reused=True,
            build_result=None,
        )
        self.tools = AgentTools(
            bundle=load_bundle(PROJECT_ROOT / "examples" / "calculator-task"),
            initialized=initialized,
            solver=SolverWorkspace(
                path=self.workspace,
                git_directory=self.root / "solver.git",
            ),
            scratch_directory=self.root / "scratch",
            deadline=time.monotonic() + 60,
        )

    def test_rejects_traversal_and_symlinks_outside_workspace(self) -> None:
        with self.assertRaisesRegex(AgentToolError, "relative"):
            self.tools.read_file("../../secret.txt", 1, 10)
        with self.assertRaisesRegex(AgentToolError, "outside"):
            self.tools.read_file("leak", 1, 10)

    def test_requires_read_before_exact_edit(self) -> None:
        with self.assertRaisesRegex(AgentToolError, "read the file"):
            self.tools.replace_text("code.py", "1", "2", 1)

        self.tools.read_file("code.py", 1, 10)
        result = self.tools.replace_text("code.py", "value = 1", "value = 2", 1)

        self.assertEqual(result["replacements"], 1)
        self.assertEqual((self.workspace / "code.py").read_text(), "value = 2\n")

    def test_command_arguments_are_not_interpreted_by_a_host_shell(self) -> None:
        process = ProcessResult(
            argv=("docker",),
            exit_code=0,
            stdout="ok",
            stderr="",
            duration_ms=1,
            timed_out=False,
        )
        with patch(
            "task_runner.agent_tools.run_in_container",
            return_value=ContainerResult(name="test", process=process),
        ) as mocked:
            self.tools.run_command(
                ["python", "-m", "pytest", "; touch /tmp/not-executed"],
                10,
            )

        self.assertEqual(
            mocked.call_args.kwargs["argv"],
            ("python", "-m", "pytest", "; touch /tmp/not-executed"),
        )

    def test_finish_requires_inspection_edit_and_visible_tests(self) -> None:
        with self.assertRaisesRegex(AgentToolError, "cannot finish yet"):
            self.tools.finish("done")


if __name__ == "__main__":
    unittest.main()
