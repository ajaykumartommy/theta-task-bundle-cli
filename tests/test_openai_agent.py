import copy
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from task_runner.config import load_bundle
from task_runner.errors import SolverError
from task_runner.initialize import Baseline, InitializedTask
from task_runner.openai_agent import OpenAIResponsesClient, solve_with_openai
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


class FakeHTTPResponse:
    def __init__(self, value):
        self.body = json.dumps(value).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self):
        return self.body


class OpenAIAgentTest(unittest.TestCase):
    def test_client_retries_one_transient_http_error(self) -> None:
        events = []
        rate_limit = urllib.error.HTTPError(
            "https://api.openai.com/v1/responses",
            429,
            "rate limited",
            {"Retry-After": "0"},
            io.BytesIO(b"try again"),
        )
        response = FakeHTTPResponse({"id": "resp_retry", "output": []})
        client = OpenAIResponsesClient(
            api_key="test-key",
            event=lambda phase, message, data: events.append((phase, message, data)),
        )

        with mock.patch(
            "task_runner.openai_agent.urllib.request.urlopen",
            side_effect=[rate_limit, response],
        ) as urlopen:
            value = client.create({"model": "test-model"}, timeout_seconds=30)

        self.assertEqual(value["id"], "resp_retry")
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(events[0][0], "agent")
        self.assertEqual(events[0][1], "retrying transient model request")
        self.assertEqual(events[0][2]["status_code"], 429)

    def test_client_does_not_retry_permanent_http_error(self) -> None:
        unauthorized = urllib.error.HTTPError(
            "https://api.openai.com/v1/responses",
            401,
            "unauthorized",
            {},
            io.BytesIO(b"bad key"),
        )
        client = OpenAIResponsesClient(api_key="test-key")

        with mock.patch(
            "task_runner.openai_agent.urllib.request.urlopen",
            side_effect=unauthorized,
        ) as urlopen:
            with self.assertRaisesRegex(SolverError, "HTTP 401: bad key"):
                client.create({"model": "test-model"}, timeout_seconds=30)

        self.assertEqual(urlopen.call_count, 1)

    def test_client_retries_a_transient_error_only_once(self) -> None:
        errors = [
            urllib.error.HTTPError(
                "https://api.openai.com/v1/responses",
                503,
                "unavailable",
                {"Retry-After": "0"},
                io.BytesIO(message),
            )
            for message in (b"first", b"second")
        ]
        client = OpenAIResponsesClient(api_key="test-key")

        with mock.patch(
            "task_runner.openai_agent.urllib.request.urlopen",
            side_effect=errors,
        ) as urlopen:
            with self.assertRaisesRegex(SolverError, "HTTP 503: second"):
                client.create({"model": "test-model"}, timeout_seconds=30)

        self.assertEqual(urlopen.call_count, 2)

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
