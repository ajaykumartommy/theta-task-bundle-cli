"""Path-confined tools exposed to an iterative coding agent."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Sequence, Set

from task_runner.config import BundleConfig
from task_runner.container import run_in_container
from task_runner.errors import SolverError
from task_runner.initialize import InitializedTask
from task_runner.solver import SolverWorkspace


MAX_FILE_BYTES = 256 * 1024
MAX_TOOL_OUTPUT_CHARS = 16_000
MAX_LIST_ENTRIES = 500
MAX_SEARCH_MATCHES = 80


class AgentToolError(ValueError):
    """A recoverable, model-visible tool input or execution error."""


class AgentTools:
    def __init__(
        self,
        *,
        bundle: BundleConfig,
        initialized: InitializedTask,
        solver: SolverWorkspace,
        scratch_directory: Path,
        deadline: float,
    ):
        self.bundle = bundle
        self.initialized = initialized
        self.solver = solver
        self.workspace_root = solver.path.resolve()
        self.scratch_directory = scratch_directory
        self.deadline = deadline
        self.read_paths: Set[Path] = set()
        self.inspection_count = 0
        self.edit_count = 0
        self.test_count = 0
        self.command_count = 0
        self.finished_summary = ""

    def _remaining_seconds(self) -> int:
        remaining = int(self.deadline - time.monotonic())
        if remaining <= 0:
            raise SolverError("agent exceeded its wall-clock budget")
        return remaining

    def _atomic_write_text(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        current = path.parent
        while current != self.workspace_root:
            mode = stat.S_IMODE(os.lstat(current).st_mode)
            os.chmod(current, mode | stat.S_IRWXO)
            current = current.parent
        existing_mode = (
            stat.S_IMODE(os.lstat(path).st_mode) if path.exists() else 0o666
        )
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".theta-edit-",
            dir=str(path.parent),
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(content)
            os.chmod(temporary, existing_mode | stat.S_IROTH | stat.S_IWOTH)
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()

    def _resolve(self, value: object, *, allow_root: bool = False) -> Path:
        if not isinstance(value, str) or not value or "\x00" in value:
            raise AgentToolError("path must be a non-empty string")
        relative = PurePosixPath(value)
        if relative.is_absolute() or ".." in relative.parts:
            raise AgentToolError("path must remain relative to the solver workspace")
        if ".git" in relative.parts:
            raise AgentToolError("Git metadata is outside the solver boundary")
        if not allow_root and relative == PurePosixPath("."):
            raise AgentToolError("path must identify a file")
        candidate = (self.workspace_root / Path(*relative.parts)).resolve(strict=False)
        try:
            candidate.relative_to(self.workspace_root)
        except ValueError as exc:
            raise AgentToolError("path resolves outside the solver workspace") from exc
        return candidate

    @staticmethod
    def _bounded(value: str) -> str:
        if len(value) <= MAX_TOOL_OUTPUT_CHARS:
            return value
        return value[:MAX_TOOL_OUTPUT_CHARS] + "\n... output truncated ..."

    def list_files(self, path: object, depth: object) -> Dict[str, Any]:
        directory = self._resolve(path, allow_root=True)
        if not isinstance(depth, int) or isinstance(depth, bool) or not 1 <= depth <= 4:
            raise AgentToolError("depth must be an integer between 1 and 4")
        if not directory.is_dir():
            raise AgentToolError("path is not a directory")
        root_depth = len(directory.parts)
        entries: List[Dict[str, Any]] = []
        for current, directories, files in os.walk(directory, followlinks=False):
            current_path = Path(current)
            relative_depth = len(current_path.parts) - root_depth
            directories[:] = sorted(
                name for name in directories if name != ".git"
            )
            if relative_depth >= depth:
                directories[:] = []
            names = sorted(directories + files)
            for name in names:
                candidate = current_path / name
                relative = candidate.relative_to(self.workspace_root).as_posix()
                if candidate.is_symlink():
                    kind = "symlink"
                    size = None
                elif candidate.is_dir():
                    kind = "directory"
                    size = None
                else:
                    kind = "file"
                    size = candidate.stat().st_size
                entries.append({"path": relative, "type": kind, "size": size})
                if len(entries) >= MAX_LIST_ENTRIES:
                    self.inspection_count += 1
                    return {"entries": entries, "truncated": True}
        self.inspection_count += 1
        return {"entries": entries, "truncated": False}

    def read_file(
        self,
        path: object,
        start_line: object,
        end_line: object,
    ) -> Dict[str, Any]:
        candidate = self._resolve(path)
        if not candidate.is_file() or candidate.is_symlink():
            raise AgentToolError("path is not a regular file")
        if candidate.stat().st_size > MAX_FILE_BYTES:
            raise AgentToolError(f"file exceeds the {MAX_FILE_BYTES}-byte read limit")
        if (
            not isinstance(start_line, int)
            or isinstance(start_line, bool)
            or not isinstance(end_line, int)
            or isinstance(end_line, bool)
            or start_line < 1
            or end_line < start_line
            or end_line - start_line > 1000
        ):
            raise AgentToolError("line range must be positive and span at most 1001 lines")
        content = candidate.read_text(encoding="utf-8", errors="replace")
        lines = content.splitlines()
        selected = lines[start_line - 1 : end_line]
        self.read_paths.add(candidate)
        self.inspection_count += 1
        return {
            "path": candidate.relative_to(self.workspace_root).as_posix(),
            "start_line": start_line,
            "end_line": min(end_line, len(lines)),
            "total_lines": len(lines),
            "content": self._bounded(
                "\n".join(
                    f"{number}: {line}"
                    for number, line in enumerate(selected, start=start_line)
                )
            ),
        }

    def search_text(self, path: object, query: object) -> Dict[str, Any]:
        candidate = self._resolve(path, allow_root=True)
        if not isinstance(query, str) or not query or len(query) > 500:
            raise AgentToolError("query must be a non-empty literal of at most 500 characters")
        if not candidate.exists():
            raise AgentToolError("search path does not exist")
        paths = [candidate] if candidate.is_file() else candidate.rglob("*")
        matches = []
        for file_path in paths:
            if len(matches) >= MAX_SEARCH_MATCHES:
                break
            if file_path.is_symlink() or not file_path.is_file():
                continue
            if ".git" in file_path.relative_to(self.workspace_root).parts:
                continue
            try:
                data = file_path.read_bytes()
            except OSError:
                continue
            if len(data) > MAX_FILE_BYTES or b"\x00" in data:
                continue
            text = data.decode("utf-8", errors="replace")
            for line_number, line in enumerate(text.splitlines(), start=1):
                if query in line:
                    matches.append(
                        {
                            "path": file_path.relative_to(self.workspace_root).as_posix(),
                            "line": line_number,
                            "text": line[:500],
                        }
                    )
                    if len(matches) >= MAX_SEARCH_MATCHES:
                        break
        self.inspection_count += 1
        return {"matches": matches, "truncated": len(matches) >= MAX_SEARCH_MATCHES}

    def replace_text(
        self,
        path: object,
        old: object,
        new: object,
        expected_replacements: object,
    ) -> Dict[str, Any]:
        candidate = self._resolve(path)
        if candidate not in self.read_paths:
            raise AgentToolError("read the file before editing it")
        if not isinstance(old, str) or not old:
            raise AgentToolError("old text must be a non-empty string")
        if not isinstance(new, str):
            raise AgentToolError("new text must be a string")
        if (
            not isinstance(expected_replacements, int)
            or isinstance(expected_replacements, bool)
            or not 1 <= expected_replacements <= 100
        ):
            raise AgentToolError("expected_replacements must be between 1 and 100")
        content = candidate.read_text(encoding="utf-8")
        actual = content.count(old)
        if actual != expected_replacements:
            raise AgentToolError(
                f"replacement count was {actual}; expected {expected_replacements}"
            )
        updated = content.replace(old, new)
        if len(updated.encode("utf-8")) > MAX_FILE_BYTES:
            raise AgentToolError("edited file exceeds the file size limit")
        self._atomic_write_text(candidate, updated)
        self.edit_count += 1
        return {"path": str(path), "replacements": actual}

    def write_file(self, path: object, content: object) -> Dict[str, Any]:
        candidate = self._resolve(path)
        if not isinstance(content, str):
            raise AgentToolError("content must be a string")
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise AgentToolError("content exceeds the file size limit")
        if candidate.exists() and candidate not in self.read_paths:
            raise AgentToolError("read an existing file before overwriting it")
        self._atomic_write_text(candidate, content)
        self.edit_count += 1
        return {"path": str(path), "bytes": len(content.encode("utf-8"))}

    def delete_file(self, path: object) -> Dict[str, Any]:
        candidate = self._resolve(path)
        if candidate not in self.read_paths:
            raise AgentToolError("read the file before deleting it")
        if not candidate.is_file() or candidate.is_symlink():
            raise AgentToolError("path is not a regular file")
        candidate.unlink()
        self.edit_count += 1
        return {"path": str(path), "deleted": True}

    def run_command(self, argv: object, timeout_seconds: object) -> Dict[str, Any]:
        if (
            not isinstance(argv, list)
            or not argv
            or len(argv) > 32
            or any(
                not isinstance(argument, str)
                or not argument
                or "\x00" in argument
                or len(argument) > 4000
                for argument in argv
            )
        ):
            raise AgentToolError("argv must contain 1-32 bounded non-empty strings")
        executable = argv[0]
        if "/" in executable or executable not in self.bundle.solver.allowed_commands:
            allowed = ", ".join(self.bundle.solver.allowed_commands)
            raise AgentToolError(f"command must be allowlisted; allowed: {allowed}")
        if (
            not isinstance(timeout_seconds, int)
            or isinstance(timeout_seconds, bool)
            or not 1 <= timeout_seconds <= 300
        ):
            raise AgentToolError("timeout_seconds must be between 1 and 300")
        timeout = min(timeout_seconds, self._remaining_seconds())
        self.command_count += 1
        report_directory = (
            self.scratch_directory / f"command-{self.command_count:03d}"
        )
        container = run_in_container(
            image=self.initialized.image_tag,
            workspace=self.solver.path,
            workdir=self.bundle.environment.workdir,
            report_directory=report_directory,
            argv=tuple(argv),
            timeout_seconds=timeout,
            workspace_readonly=False,
        )
        result = container.process
        self.read_paths.clear()
        return {
            "argv": argv,
            "exit_code": result.exit_code,
            "timed_out": result.timed_out,
            "duration_ms": result.duration_ms,
            "stdout": self._bounded(result.stdout),
            "stderr": self._bounded(result.stderr),
        }

    def run_visible_tests(self) -> Dict[str, Any]:
        self.test_count += 1
        return self.run_command(
            list(self.bundle.solver.visible_test_command),
            min(300, self._remaining_seconds()),
        )

    def finish(self, summary: object) -> Dict[str, Any]:
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 2000:
            raise AgentToolError("summary must contain 1-2000 characters")
        missing = []
        if not self.inspection_count:
            missing.append("inspect the repository")
        if not self.edit_count:
            missing.append("make at least one edit")
        if not self.test_count:
            missing.append("run the configured visible tests")
        if missing:
            raise AgentToolError("cannot finish yet: " + ", ".join(missing))
        self.finished_summary = summary.strip()
        return {"accepted": True, "summary": self.finished_summary}

    def execute(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        dispatch = {
            "list_files": lambda: self.list_files(arguments.get("path"), arguments.get("depth")),
            "read_file": lambda: self.read_file(
                arguments.get("path"),
                arguments.get("start_line"),
                arguments.get("end_line"),
            ),
            "search_text": lambda: self.search_text(
                arguments.get("path"), arguments.get("query")
            ),
            "replace_text": lambda: self.replace_text(
                arguments.get("path"),
                arguments.get("old"),
                arguments.get("new"),
                arguments.get("expected_replacements"),
            ),
            "write_file": lambda: self.write_file(
                arguments.get("path"), arguments.get("content")
            ),
            "delete_file": lambda: self.delete_file(arguments.get("path")),
            "run_command": lambda: self.run_command(
                arguments.get("argv"), arguments.get("timeout_seconds")
            ),
            "run_visible_tests": self.run_visible_tests,
            "finish": lambda: self.finish(arguments.get("summary")),
        }
        action = dispatch.get(name)
        if action is None:
            raise AgentToolError(f"unknown tool: {name}")
        return action()


def tool_output(value: Dict[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=True)
    if len(encoded) <= MAX_TOOL_OUTPUT_CHARS:
        return encoded
    return json.dumps(
        {
            "ok": value.get("ok", False),
            "truncated": True,
            "preview": encoded[: MAX_TOOL_OUTPUT_CHARS - 200],
        },
        sort_keys=True,
        ensure_ascii=True,
    )
