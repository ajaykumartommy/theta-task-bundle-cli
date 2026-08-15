"""Domain errors surfaced by the CLI with stable machine-readable codes."""


class TaskRunnerError(Exception):
    """Base class for expected task-runner failures."""

    code = "task_runner_error"


class ConfigError(TaskRunnerError):
    """Raised when a task bundle is malformed or unsafe."""

    code = "invalid_bundle"


class RecordNotFoundError(TaskRunnerError):
    """Raised when a requested database record does not exist."""

    code = "record_not_found"

