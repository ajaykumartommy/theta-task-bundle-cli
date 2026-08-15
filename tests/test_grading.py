import tempfile
import unittest
from pathlib import Path

from task_runner.config import load_bundle
from task_runner.errors import PatchApplicationError
from task_runner.grading import grade_frozen_patch
from task_runner.initialize import Baseline, InitializedTask
from task_runner.solver import FrozenPatch
from task_runner.state import StateLayout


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


if __name__ == "__main__":
    unittest.main()
