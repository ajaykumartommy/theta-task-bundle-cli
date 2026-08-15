import json
import shutil
import tempfile
import unittest
from pathlib import Path

from task_runner.config import load_bundle
from task_runner.fingerprint import compute_fingerprints


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_BUNDLE = PROJECT_ROOT / "examples" / "calculator-task"


class FingerprintTest(unittest.TestCase):
    def copy_bundle(self) -> Path:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        destination = Path(temporary.name) / "bundle"
        shutil.copytree(EXAMPLE_BUNDLE, destination)
        return destination

    def test_fingerprints_are_stable_for_same_inputs(self) -> None:
        first = compute_fingerprints(load_bundle(EXAMPLE_BUNDLE))
        second = compute_fingerprints(load_bundle(EXAMPLE_BUNDLE))
        self.assertEqual(first, second)

    def test_hidden_test_change_invalidates_validation_but_not_build(self) -> None:
        root = self.copy_bundle()
        before = compute_fingerprints(load_bundle(root))
        hidden_patch = root / "hidden" / "tests.patch"
        hidden_patch.write_text(
            hidden_patch.read_text(encoding="utf-8") + "\n# changed\n",
            encoding="utf-8",
        )

        after = compute_fingerprints(load_bundle(root))

        self.assertEqual(before.build, after.build)
        self.assertNotEqual(before.validation, after.validation)
        self.assertNotEqual(before.run, after.run)

    def test_repository_change_invalidates_every_layer(self) -> None:
        root = self.copy_bundle()
        before = compute_fingerprints(load_bundle(root))
        calculator = root / "repository" / "calculator.py"
        calculator.write_text(
            calculator.read_text(encoding="utf-8") + "\n",
            encoding="utf-8",
        )

        after = compute_fingerprints(load_bundle(root))

        self.assertNotEqual(before.build, after.build)
        self.assertNotEqual(before.validation, after.validation)
        self.assertNotEqual(before.run, after.run)

    def test_description_change_only_invalidates_run(self) -> None:
        root = self.copy_bundle()
        before = compute_fingerprints(load_bundle(root))
        description = root / "description.md"
        description.write_text(
            description.read_text(encoding="utf-8") + "\nBe precise.\n",
            encoding="utf-8",
        )

        after = compute_fingerprints(load_bundle(root))

        self.assertEqual(before.build, after.build)
        self.assertEqual(before.validation, after.validation)
        self.assertNotEqual(before.run, after.run)

    def test_solver_redaction_change_only_invalidates_run(self) -> None:
        root = self.copy_bundle()
        config_path = root / "task.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["patches"]["solver_redaction"] = "hidden/solver-redaction.patch"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        redaction = root / "hidden" / "solver-redaction.patch"
        redaction.write_text("first\n", encoding="utf-8")
        before = compute_fingerprints(load_bundle(root))

        redaction.write_text("second\n", encoding="utf-8")
        after = compute_fingerprints(load_bundle(root))

        self.assertEqual(before.build, after.build)
        self.assertEqual(before.validation, after.validation)
        self.assertNotEqual(before.run, after.run)


if __name__ == "__main__":
    unittest.main()
