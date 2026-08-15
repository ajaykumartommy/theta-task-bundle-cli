import json
import shutil
import tempfile
import unittest
from pathlib import Path

from task_runner.config import load_bundle
from task_runner.errors import ConfigError
from task_runner.workspace import apply_patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_BUNDLE = PROJECT_ROOT / "examples" / "calculator-task"


class BundleConfigTest(unittest.TestCase):
    def copy_bundle(self) -> Path:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        destination = Path(temporary.name) / "bundle"
        shutil.copytree(EXAMPLE_BUNDLE, destination)
        return destination

    def rewrite(self, root: Path, mutate) -> None:
        config_path = root / "task.json"
        value = json.loads(config_path.read_text(encoding="utf-8"))
        mutate(value)
        config_path.write_text(json.dumps(value), encoding="utf-8")

    def test_loads_complete_example(self) -> None:
        bundle = load_bundle(EXAMPLE_BUNDLE)

        self.assertEqual(bundle.task_id, "calculator-addition")
        self.assertEqual(bundle.repository.kind, "local")
        self.assertEqual(len(bundle.tests.fail_to_pass), 2)
        self.assertEqual(len(bundle.tests.pass_to_pass), 1)
        self.assertEqual(bundle.solver.allowed_commands, ("python",))
        self.assertIsNone(bundle.patches.solver_redaction)

    def test_example_golden_patch_applies_to_its_repository(self) -> None:
        root = self.copy_bundle()
        bundle = load_bundle(root)

        assert bundle.repository.path is not None
        apply_patch(
            bundle.repository.path,
            bundle.patches.golden,
            "example golden solution",
        )

        implementation = (bundle.repository.path / "calculator.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("return a + b", implementation)

    def test_loads_optional_solver_redaction_inside_bundle(self) -> None:
        root = self.copy_bundle()
        redaction = root / "hidden" / "solver-redaction.patch"
        redaction.write_text("example redaction\n", encoding="utf-8")
        self.rewrite(
            root,
            lambda value: value["patches"].update(
                solver_redaction="hidden/solver-redaction.patch"
            ),
        )

        bundle = load_bundle(root)

        self.assertEqual(bundle.patches.solver_redaction, redaction.resolve())

    def test_rejects_path_escape(self) -> None:
        root = self.copy_bundle()
        self.rewrite(root, lambda value: value.update(description="../outside.txt"))

        with self.assertRaisesRegex(ConfigError, "escapes the bundle root"):
            load_bundle(root)

    def test_rejects_unknown_fields(self) -> None:
        root = self.copy_bundle()
        self.rewrite(root, lambda value: value.update(surprise=True))

        with self.assertRaisesRegex(ConfigError, "unknown fields: surprise"):
            load_bundle(root)

    def test_requires_structured_report_placeholder(self) -> None:
        root = self.copy_bundle()

        def remove_report(value) -> None:
            value["tests"]["command"] = [
                item for item in value["tests"]["command"] if "{report}" not in item
            ]

        self.rewrite(root, remove_report)
        with self.assertRaisesRegex(
            ConfigError, r"must contain a \{report\} placeholder"
        ):
            load_bundle(root)

    def test_rejects_selector_in_both_buckets(self) -> None:
        root = self.copy_bundle()

        def overlap(value) -> None:
            value["tests"]["pass_to_pass"] = [value["tests"]["fail_to_pass"][0]]

        self.rewrite(root, overlap)
        with self.assertRaisesRegex(ConfigError, "cannot appear in both"):
            load_bundle(root)

    def test_rejects_non_relative_grading_selector_paths(self) -> None:
        for selector in (
            "../secret.py::test_secret",
            "/secret.py::test_secret",
            "./tests/test_hidden.py::test_secret",
        ):
            with self.subTest(selector=selector):
                root = self.copy_bundle()
                self.rewrite(
                    root,
                    lambda value: value["tests"].update(
                        fail_to_pass=[selector]
                    ),
                )

                with self.assertRaisesRegex(
                    ConfigError,
                    "normalized repository-relative paths",
                ):
                    load_bundle(root)

    def test_visible_test_executable_must_be_allowlisted(self) -> None:
        root = self.copy_bundle()
        self.rewrite(root, lambda value: value["solver"].update(allowed_commands=["npm"]))

        with self.assertRaisesRegex(ConfigError, "must appear"):
            load_bundle(root)


if __name__ == "__main__":
    unittest.main()
