"""SQLite persistence for commands, events, artifacts, and test results."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import AbstractContextManager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Type

from task_runner.errors import TaskRunnerError
from task_runner.models import CommandStatus, TestResult


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS commands (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    bundle_fingerprint TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    summary_json TEXT NOT NULL DEFAULT '{}',
    error_code TEXT,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    command_id TEXT NOT NULL REFERENCES commands(id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    phase TEXT NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    data_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(command_id, sequence)
);

CREATE TABLE IF NOT EXISTS artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    command_id TEXT NOT NULL REFERENCES commands(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS test_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    command_id TEXT NOT NULL REFERENCES commands(id) ON DELETE CASCADE,
    phase TEXT NOT NULL,
    bucket TEXT NOT NULL,
    selector TEXT NOT NULL,
    outcome TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    exit_code INTEGER,
    detail TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_commands_task_kind
    ON commands(task_id, kind, started_at);
CREATE INDEX IF NOT EXISTS idx_test_results_command
    ON test_results(command_id, phase, bucket);

PRAGMA user_version = 1;
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class Database:
    def __init__(self, path: Path):
        self.path = path.expanduser().resolve()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.path))
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(SCHEMA)

    def command(
        self,
        *,
        task_id: str,
        kind: str,
        bundle_fingerprint: str,
    ) -> "CommandSession":
        self.initialize()
        return CommandSession(
            database=self,
            task_id=task_id,
            kind=kind,
            bundle_fingerprint=bundle_fingerprint,
        )

    def _begin_command(self, task_id: str, kind: str, bundle_fingerprint: str) -> str:
        command_id = "cmd_" + uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO commands (
                    id, task_id, kind, status, bundle_fingerprint, started_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    command_id,
                    task_id,
                    kind,
                    CommandStatus.RUNNING.value,
                    bundle_fingerprint,
                    utc_now(),
                ),
            )
        return command_id

    def finish_command(
        self,
        command_id: str,
        *,
        status: CommandStatus,
        summary: Optional[Dict[str, Any]] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> None:
        if status is CommandStatus.RUNNING:
            raise ValueError("finish_command requires a terminal status")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE commands
                SET status = ?, finished_at = ?, summary_json = ?,
                    error_code = ?, error_message = ?
                WHERE id = ? AND status = 'running'
                """,
                (
                    status.value,
                    utc_now(),
                    json.dumps(summary or {}, sort_keys=True),
                    error_code,
                    error_message,
                    command_id,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError(f"command is missing or already finalized: {command_id}")

    def record_event(
        self,
        command_id: str,
        *,
        phase: str,
        level: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO events (
                    command_id, sequence, occurred_at, phase, level, message, data_json
                )
                SELECT ?, COALESCE(MAX(sequence), 0) + 1, ?, ?, ?, ?, ?
                FROM events WHERE command_id = ?
                """,
                (
                    command_id,
                    utc_now(),
                    phase,
                    level,
                    message,
                    json.dumps(data or {}, sort_keys=True),
                    command_id,
                ),
            )

    def record_artifact(
        self,
        command_id: str,
        *,
        kind: str,
        path: str,
        sha256: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO artifacts (command_id, kind, path, sha256) VALUES (?, ?, ?, ?)",
                (command_id, kind, path, sha256),
            )

    def record_test_result(self, command_id: str, result: TestResult) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO test_results (
                    command_id, phase, bucket, selector, outcome,
                    duration_ms, exit_code, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    command_id,
                    result.phase,
                    result.bucket,
                    result.selector,
                    result.outcome.value,
                    result.duration_ms,
                    result.exit_code,
                    result.detail,
                ),
            )

    def list_commands(self, limit: int = 20) -> list:
        """Return the most recent commands, newest first, with parsed summaries."""

        bounded_limit = max(1, min(int(limit), 500))
        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, task_id, kind, status, started_at, finished_at,
                       summary_json, error_code, error_message
                FROM commands
                ORDER BY started_at DESC, id DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()

        commands = []
        for row in rows:
            value = dict(row)
            value["summary"] = json.loads(value.pop("summary_json"))
            commands.append(value)
        return commands

    def get_command(self, command_id: str) -> Optional[Dict[str, Any]]:
        self.initialize()
        with self._connect() as connection:
            command = connection.execute(
                "SELECT * FROM commands WHERE id = ?",
                (command_id,),
            ).fetchone()
            if command is None:
                return None
            events = connection.execute(
                "SELECT * FROM events WHERE command_id = ? ORDER BY sequence",
                (command_id,),
            ).fetchall()
            artifacts = connection.execute(
                "SELECT kind, path, sha256 FROM artifacts WHERE command_id = ? ORDER BY id",
                (command_id,),
            ).fetchall()
            results = connection.execute(
                """
                SELECT phase, bucket, selector, outcome, duration_ms, exit_code, detail
                FROM test_results WHERE command_id = ? ORDER BY id
                """,
                (command_id,),
            ).fetchall()

        value = dict(command)
        value["summary"] = json.loads(value.pop("summary_json"))
        value["events"] = []
        for row in events:
            event = dict(row)
            event.pop("id")
            event.pop("command_id")
            event["data"] = json.loads(event.pop("data_json"))
            value["events"].append(event)
        value["artifacts"] = [dict(row) for row in artifacts]
        value["test_results"] = [dict(row) for row in results]
        return value


class CommandSession(AbstractContextManager):
    def __init__(
        self,
        *,
        database: Database,
        task_id: str,
        kind: str,
        bundle_fingerprint: str,
    ):
        self.database = database
        self.task_id = task_id
        self.kind = kind
        self.bundle_fingerprint = bundle_fingerprint
        self.command_id: Optional[str] = None
        self._finished = False

    def __enter__(self) -> "CommandSession":
        self.command_id = self.database._begin_command(
            self.task_id,
            self.kind,
            self.bundle_fingerprint,
        )
        return self

    def _id(self) -> str:
        if self.command_id is None:
            raise RuntimeError("command session has not started")
        return self.command_id

    @property
    def id(self) -> str:
        return self._id()

    def event(
        self,
        *,
        phase: str,
        message: str,
        level: str = "info",
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.database.record_event(
            self._id(),
            phase=phase,
            level=level,
            message=message,
            data=data,
        )

    def artifact(self, *, kind: str, path: str, sha256: str) -> None:
        self.database.record_artifact(
            self._id(),
            kind=kind,
            path=path,
            sha256=sha256,
        )

    def test_result(self, result: TestResult) -> None:
        self.database.record_test_result(self._id(), result)

    def succeed(self, summary: Optional[Dict[str, Any]] = None) -> None:
        self.database.finish_command(
            self._id(),
            status=CommandStatus.SUCCEEDED,
            summary=summary,
        )
        self._finished = True

    def fail(self, *, code: str, message: str) -> None:
        self.database.finish_command(
            self._id(),
            status=CommandStatus.FAILED,
            error_code=code,
            error_message=message,
        )
        self._finished = True

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        traceback: Any,
    ) -> Optional[bool]:
        if not self._finished:
            if exc is None:
                self.succeed()
            else:
                code = exc.code if isinstance(exc, TaskRunnerError) else "unexpected_error"
                self.fail(code=code, message=str(exc))
        return None
