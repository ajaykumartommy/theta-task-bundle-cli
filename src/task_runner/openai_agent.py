"""A bounded Responses API coding-agent loop with explicit local tools."""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from task_runner.agent_tools import AgentToolError, AgentTools, tool_output
from task_runner.config import BundleConfig
from task_runner.errors import SolverError
from task_runner.initialize import InitializedTask
from task_runner.solver import SolverResult, SolverWorkspace


RESPONSES_URL = "https://api.openai.com/v1/responses"
EventCallback = Callable[[str, str, Optional[Dict[str, object]]], None]
TRANSIENT_HTTP_STATUS = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_DELAY_SECONDS = 2.0


def _object_schema(properties: Dict[str, Any], required: List[str]) -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


AGENT_TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "name": "list_files",
        "description": "List bounded repository entries under a relative directory.",
        "parameters": _object_schema(
            {
                "path": {"type": "string", "description": "Relative directory or ."},
                "depth": {"type": "integer", "minimum": 1, "maximum": 4},
            },
            ["path", "depth"],
        ),
        "strict": True,
    },
    {
        "type": "function",
        "name": "search_text",
        "description": "Search for a literal string in bounded text files.",
        "parameters": _object_schema(
            {
                "path": {"type": "string", "description": "Relative file or directory"},
                "query": {"type": "string", "description": "Literal text, not a regex"},
            },
            ["path", "query"],
        ),
        "strict": True,
    },
    {
        "type": "function",
        "name": "read_file",
        "description": "Read a bounded line range from one relative text file.",
        "parameters": _object_schema(
            {
                "path": {"type": "string"},
                "start_line": {"type": "integer", "minimum": 1},
                "end_line": {"type": "integer", "minimum": 1},
            },
            ["path", "start_line", "end_line"],
        ),
        "strict": True,
    },
    {
        "type": "function",
        "name": "replace_text",
        "description": "Replace an exact string after reading the target file.",
        "parameters": _object_schema(
            {
                "path": {"type": "string"},
                "old": {"type": "string"},
                "new": {"type": "string"},
                "expected_replacements": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                },
            },
            ["path", "old", "new", "expected_replacements"],
        ),
        "strict": True,
    },
    {
        "type": "function",
        "name": "write_file",
        "description": "Create a text file, or overwrite one only after reading it.",
        "parameters": _object_schema(
            {"path": {"type": "string"}, "content": {"type": "string"}},
            ["path", "content"],
        ),
        "strict": True,
    },
    {
        "type": "function",
        "name": "delete_file",
        "description": "Delete one regular file after reading it.",
        "parameters": _object_schema(
            {"path": {"type": "string"}},
            ["path"],
        ),
        "strict": True,
    },
    {
        "type": "function",
        "name": "run_command",
        "description": (
            "Run a structured argv command from the bundle allowlist inside the "
            "network-disabled solver container. No shell parsing is performed."
        ),
        "parameters": _object_schema(
            {
                "argv": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 32,
                },
                "timeout_seconds": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 300,
                },
            },
            ["argv", "timeout_seconds"],
        ),
        "strict": True,
    },
    {
        "type": "function",
        "name": "run_visible_tests",
        "description": "Run the task's configured public test command in the solver container.",
        "parameters": _object_schema({}, []),
        "strict": True,
    },
    {
        "type": "function",
        "name": "finish",
        "description": "Finish only after inspecting, editing, and running visible tests.",
        "parameters": _object_schema(
            {"summary": {"type": "string", "maxLength": 2000}},
            ["summary"],
        ),
        "strict": True,
    },
]


AGENT_INSTRUCTIONS = """You are a coding agent working in an isolated public repository.
Solve the user's task by using the provided tools. Inspect relevant files before editing.
Use only relative paths. Hidden grading tests are unavailable and must not be guessed at or
searched for. Make the smallest robust change, run the configured visible tests, inspect any
failure, and iterate when needed. Call finish only when your implementation is ready.
"""


class OpenAIResponsesClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        event: Optional[EventCallback] = None,
    ):
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.event = event
        if not self.api_key:
            raise SolverError(
                "OPENAI_API_KEY is required for --solver openai; use --solver patch "
                "for an offline deterministic run"
            )

    def create(self, payload: Dict[str, Any], *, timeout_seconds: int) -> Dict[str, Any]:
        deadline = time.monotonic() + timeout_seconds
        body = b""
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SolverError("OpenAI Responses API request exceeded its deadline")
            request = urllib.request.Request(
                RESPONSES_URL,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=remaining) as response:
                    body = response.read()
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[-4000:]
                if attempt or exc.code not in TRANSIENT_HTTP_STATUS:
                    raise SolverError(
                        f"OpenAI Responses API returned HTTP {exc.code}: {detail}"
                    ) from exc

                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    requested_delay = float(retry_after) if retry_after else 1.0
                except ValueError:
                    requested_delay = 1.0
                retry_budget = deadline - time.monotonic()
                if retry_budget <= 0:
                    raise SolverError(
                        f"OpenAI Responses API returned HTTP {exc.code}: {detail}"
                    ) from exc
                delay = min(
                    max(requested_delay, 0.0),
                    MAX_RETRY_DELAY_SECONDS,
                    retry_budget,
                )
                if self.event is not None:
                    self.event(
                        "agent",
                        "retrying transient model request",
                        {
                            "attempt": 2,
                            "status_code": exc.code,
                            "delay_ms": int(delay * 1000),
                        },
                    )
                if delay:
                    time.sleep(delay)
            except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
                raise SolverError(f"OpenAI Responses API request failed: {exc}") from exc
        try:
            value = json.loads(body)
        except json.JSONDecodeError as exc:
            raise SolverError("OpenAI Responses API returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise SolverError("OpenAI Responses API returned an unexpected payload")
        return value


def _write_transcript(path: Path, transcript: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(transcript, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )


def solve_with_openai(
    *,
    bundle: BundleConfig,
    initialized: InitializedTask,
    solver: SolverWorkspace,
    model: str,
    max_steps: int,
    timeout_seconds: int,
    scratch_directory: Path,
    transcript_path: Path,
    event: EventCallback,
    client: Optional[OpenAIResponsesClient] = None,
    tools: Optional[AgentTools] = None,
) -> SolverResult:
    if not 1 <= max_steps <= 100:
        raise SolverError("agent max steps must be between 1 and 100")
    if not 10 <= timeout_seconds <= 3600:
        raise SolverError("agent timeout must be between 10 and 3600 seconds")
    if not model or len(model) > 200:
        raise SolverError("OpenAI model must be a non-empty bounded string")

    started = time.monotonic()
    deadline = started + timeout_seconds
    api = client or OpenAIResponsesClient(event=event)
    executor = tools or AgentTools(
        bundle=bundle,
        initialized=initialized,
        solver=solver,
        scratch_directory=scratch_directory,
        deadline=deadline,
    )
    task_description = bundle.description.read_text(encoding="utf-8")
    conversation: List[Dict[str, Any]] = [
        {"role": "user", "content": task_description}
    ]
    transcript: List[Dict[str, Any]] = [
        {
            "type": "session",
            "model": model,
            "max_steps": max_steps,
            "timeout_seconds": timeout_seconds,
        }
    ]
    steps = 0
    request_number = 0

    while True:
        remaining = int(deadline - time.monotonic())
        if remaining <= 0:
            raise SolverError("agent exceeded its wall-clock budget")
        if steps >= max_steps:
            raise SolverError(f"agent exhausted its {max_steps}-step budget")
        request_number += 1
        event(
            "agent",
            "requesting next model action",
            {"request": request_number, "steps_used": steps, "model": model},
        )
        payload = {
            "model": model,
            "store": False,
            "instructions": AGENT_INSTRUCTIONS,
            "input": conversation,
            "tools": AGENT_TOOL_DEFINITIONS,
            "tool_choice": "required",
            "parallel_tool_calls": False,
            "max_output_tokens": 4096,
        }
        response = api.create(payload, timeout_seconds=min(remaining, 180))
        if response.get("error"):
            raise SolverError(f"OpenAI Responses API error: {response['error']}")
        output = response.get("output")
        if not isinstance(output, list):
            raise SolverError("OpenAI response is missing its output list")
        conversation.extend(item for item in output if isinstance(item, dict))
        calls = [
            item
            for item in output
            if isinstance(item, dict) and item.get("type") == "function_call"
        ]
        transcript.append(
            {
                "type": "response",
                "request": request_number,
                "response_id": response.get("id"),
                "model": response.get("model", model),
                "status": response.get("status"),
                "usage": response.get("usage"),
                "output_types": [
                    item.get("type") for item in output if isinstance(item, dict)
                ],
            }
        )
        if not calls:
            _write_transcript(transcript_path, transcript)
            raise SolverError("model returned no tool call before finishing")

        for call in calls:
            if steps >= max_steps:
                _write_transcript(transcript_path, transcript)
                raise SolverError(f"agent exhausted its {max_steps}-step budget")
            steps += 1
            name = call.get("name")
            call_id = call.get("call_id")
            raw_arguments = call.get("arguments")
            if not isinstance(name, str) or not isinstance(call_id, str):
                raise SolverError("model returned a malformed function call")
            try:
                arguments = json.loads(raw_arguments)
                if not isinstance(arguments, dict):
                    raise ValueError("arguments must decode to an object")
                result = executor.execute(name, arguments)
                wrapped = {"ok": True, "result": result}
            except (json.JSONDecodeError, TypeError, ValueError, AgentToolError) as exc:
                arguments = raw_arguments
                wrapped = {"ok": False, "error": str(exc)}

            conversation.append(
                {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": tool_output(wrapped),
                }
            )
            transcript.append(
                {
                    "type": "tool",
                    "step": steps,
                    "name": name,
                    "arguments": arguments,
                    "output": wrapped,
                }
            )
            _write_transcript(transcript_path, transcript)
            event(
                "agent",
                f"agent tool {name} completed",
                {"step": steps, "ok": wrapped["ok"]},
            )
            if name == "finish" and wrapped["ok"] and executor.finished_summary:
                return SolverResult(
                    kind="openai",
                    steps=steps,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    detail=executor.finished_summary,
                )
