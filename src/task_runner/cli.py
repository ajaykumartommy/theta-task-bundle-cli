"""Command-line entry point for the task bundle runner."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from task_runner import __version__
from task_runner.commands import init_bundle, run_bundle, validate_bundle
from task_runner.config import load_bundle
from task_runner.database import Database
from task_runner.errors import RecordNotFoundError, TaskRunnerError
from task_runner.fingerprint import compute_fingerprints, sha256_file


LOG_CONTENT_LIMIT_BYTES = 64 * 1024


def _load_text_logs(record: dict) -> list:
    """Load verified stdout/stderr artifacts for explicit CLI inspection."""

    logs = []
    for artifact in record.get("artifacts", []):
        kind = artifact.get("kind", "")
        if not (kind.endswith("_stdout") or kind.endswith("_stderr")):
            continue

        entry = {
            "kind": kind,
            "path": artifact.get("path"),
            "sha256": artifact.get("sha256"),
        }
        path = Path(str(entry["path"]))
        try:
            if not path.is_file():
                entry["status"] = "missing"
            elif sha256_file(path) != entry["sha256"]:
                entry["status"] = "digest_mismatch"
            else:
                content = path.read_bytes()
                entry.update(
                    {
                        "status": "ok",
                        "content": content[:LOG_CONTENT_LIMIT_BYTES].decode(
                            "utf-8", errors="replace"
                        ),
                        "truncated": len(content) > LOG_CONTENT_LIMIT_BYTES,
                    }
                )
        except OSError as exc:
            entry.update({"status": "unreadable", "error": str(exc)})
        logs.append(entry)
    return logs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="task",
        description="Run coding-agent task bundles with reproducible grading.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    init_parser = subparsers.add_parser(
        "init",
        help="prepare a sanitized baseline and content-addressed image",
    )
    init_parser.add_argument("bundle", type=Path)
    init_parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path(".task-runner"),
    )

    validate_parser = subparsers.add_parser(
        "validate",
        help="prove baseline and golden-solution test behavior",
    )
    validate_parser.add_argument("bundle", type=Path)
    validate_parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path(".task-runner"),
    )
    validate_parser.add_argument(
        "--force",
        action="store_true",
        help="rerun validation instead of reusing an exact marker",
    )

    run_parser = subparsers.add_parser(
        "run",
        help="run a solver, freeze its patch, and grade on a fresh baseline",
    )
    run_parser.add_argument("bundle", type=Path)
    run_parser.add_argument(
        "--solver",
        choices=("patch", "openai"),
        default="patch",
        help="solver backend (default: patch)",
    )
    run_parser.add_argument(
        "--solver-patch",
        type=Path,
        help="candidate patch required by --solver patch",
    )
    run_parser.add_argument(
        "--model",
        default="gpt-5.6",
        help="OpenAI model used by --solver openai (default: gpt-5.6)",
    )
    run_parser.add_argument(
        "--agent-max-steps",
        type=int,
        default=30,
        help="maximum model tool calls (default: 30)",
    )
    run_parser.add_argument(
        "--agent-timeout-seconds",
        type=int,
        default=900,
        help="whole-agent wall-clock limit (default: 900)",
    )
    run_parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path(".task-runner"),
    )
    run_parser.add_argument(
        "--force-validation",
        action="store_true",
        help="rerun baseline validation before starting the solver",
    )

    fingerprint_parser = subparsers.add_parser(
        "fingerprint",
        help="print content fingerprints for a task bundle",
    )
    fingerprint_parser.add_argument("bundle", type=Path)

    list_parser = subparsers.add_parser(
        "list",
        help="list recent recorded commands, newest first",
    )
    list_parser.add_argument(
        "--database",
        type=Path,
        default=Path(".task-runner/state.db"),
    )
    list_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="maximum number of commands to show (default: 20)",
    )

    show_parser = subparsers.add_parser(
        "show",
        help="show a recorded command and its structured logs",
    )
    show_parser.add_argument("command_id")
    show_parser.add_argument(
        "--database",
        type=Path,
        default=Path(".task-runner/state.db"),
    )
    show_parser.add_argument(
        "--with-logs",
        action="store_true",
        help="include verified, size-bounded stdout/stderr artifact contents",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            print(
                json.dumps(
                    init_bundle(args.bundle, args.state_dir),
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        if args.command == "validate":
            print(
                json.dumps(
                    validate_bundle(
                        args.bundle,
                        args.state_dir,
                        reuse=not args.force,
                    ),
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        if args.command == "run":
            print(
                json.dumps(
                    run_bundle(
                        args.bundle,
                        args.state_dir,
                        solver_kind=args.solver,
                        solver_patch=args.solver_patch,
                        openai_model=args.model,
                        agent_max_steps=args.agent_max_steps,
                        agent_timeout_seconds=args.agent_timeout_seconds,
                        reuse_validation=not args.force_validation,
                    ),
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        if args.command == "fingerprint":
            bundle = load_bundle(args.bundle)
            fingerprints = compute_fingerprints(bundle)
            print(
                json.dumps(
                    {
                        "task_id": bundle.task_id,
                        "build": fingerprints.build,
                        "validation": fingerprints.validation,
                        "run": fingerprints.run,
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        if args.command == "list":
            if not args.database.is_file():
                raise RecordNotFoundError(f"database does not exist: {args.database}")
            commands = Database(args.database).list_commands(args.limit)
            print(json.dumps(commands, indent=2, sort_keys=True))
            return 0
        if args.command == "show":
            if not args.database.is_file():
                raise RecordNotFoundError(f"database does not exist: {args.database}")
            record = Database(args.database).get_command(args.command_id)
            if record is None:
                raise RecordNotFoundError(f"command does not exist: {args.command_id}")
            if args.with_logs:
                record["logs"] = _load_text_logs(record)
            print(json.dumps(record, indent=2, sort_keys=True))
            return 0
    except TaskRunnerError as exc:
        print(f"error[{exc.code}]: {exc}", file=sys.stderr)
        return 2

    parser.print_help()
    return 0
