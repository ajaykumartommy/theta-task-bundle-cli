import copy
import json
import tempfile
import unittest
from pathlib import Path

from task_runner.config import load_bundle
from task_runner.initialize import Baseline, InitializedTask
from task_runner.openai_agent import solve_with_openai
from task_runner.solver import SolverWorkspace


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class FakeClient:
    def __init__(self):
        self.payloads = []
        self.calls = [
            ("list_files", {"path": ".", "depth": 2}),
            ("read_file", {"path": "calculator.py", "start_line": 1, "end_line": 50}),
            (
                "replace_text",
                {
                    "path": "calculator.py",
                    "old": "return a * b",
                    "new": "return a + b",
                    "expected_replacements": 1,
                },
            ),
            ("run_visible_tests", {}),
            ("finish", {"summary": "Fixed addition and verified visible tests."}),
        ]

    def create(self, payload, *, timeout_seconds):
        self.payloads.append(copy.deepcopy(payload))
        index = len(self.payloads) - 1
        name, arguments = self.calls[index]
        return {
            "id": f"resp_{index}",
            "model": "test-model",
            "status": "completed",
            "usage": {"input_tokens": 1, "output_tokens": 1},
            "output": [
                {"type": "reasoning", "id": f"reasoning_{index}", "summary": []},
                {
                    "type": "function_call",
                    "call_id": f"call_{index}",
                    "name": name,
                    "arguments": json.dumps(arguments),
                },
            ],
        }


class FakeTools:
    def __init__(self):
        self.names = []
        self.finished_summary = ""

    def execute(self, name, arguments):
        self.names.append(name)
        if name == "finish":
            self.finished_summary = arguments["summary"]
        return {"accepted": True}


class OpenAIAgentTest(unittest.TestCase):
    def test_iterates_through_tools_and_replays_reasoning_items(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace = root / "workspace"
            workspace.mkdir()
            client = FakeClient()
            tools = FakeTools()
            bundle = load_bundle(PROJECT_ROOT / "examples" / "calculator-task")
            baseline = Baseline(path=workspace, commit="a" * 40, reused=False)
            result = solve_with_openai(
                bundle=bundle,
                initialized=InitializedTask(
                    baseline=baseline,
                    image_tag="example:test",
                    image_id="sha256:test",
                    image_reused=True,
                    build_result=None,
                ),
                solver=SolverWorkspace(
                    path=workspace,
                    git_directory=root / "solver.git",
                ),
                model="test-model",
                max_steps=10,
                timeout_seconds=60,
                scratch_directory=root / "scratch",
                transcript_path=root / "transcript.json",
                event=lambda phase, message, data: None,
                client=client,
                tools=tools,
            )

            transcript = json.loads((root / "transcript.json").read_text())

        self.assertEqual(result.kind, "openai")
        self.assertEqual(result.steps, 5)
        self.assertEqual(tools.names[-1], "finish")
        second_input = client.payloads[1]["input"]
        self.assertTrue(any(item.get("type") == "reasoning" for item in second_input))
        self.assertTrue(
            any(item.get("type") == "function_call_output" for item in second_input)
        )
        self.assertEqual(len([item for item in transcript if item["type"] == "tool"]), 5)
        self.assertFalse(client.payloads[0]["store"])
        self.assertEqual(
            client.payloads[0]["input"],
            [{"role": "user", "content": bundle.description.read_text(encoding="utf-8")}],
        )
        initial_payload = json.dumps(client.payloads[0], sort_keys=True)
        for selector in (*bundle.tests.fail_to_pass, *bundle.tests.pass_to_pass):
            self.assertNotIn(selector, initial_payload)
        self.assertNotIn(str(bundle.patches.hidden_tests), initial_payload)
        self.assertNotIn(str(bundle.patches.golden), initial_payload)


if __name__ == "__main__":
    unittest.main()
