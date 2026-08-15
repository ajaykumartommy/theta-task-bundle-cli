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


class ProcessExecutionError(TaskRunnerError):
    """Raised when a trusted host-side command cannot complete."""

    code = "process_failed"


class InitializationError(TaskRunnerError):
    """Raised when a baseline or its container image cannot be initialized."""

    code = "initialization_failed"


class ValidationError(TaskRunnerError):
    """Raised when a bundle does not satisfy its declared test contract."""

    code = "validation_failed"


class ContainerCleanupError(TaskRunnerError):
    """Raised when a disposable container cannot be stopped and removed."""

    code = "container_cleanup_failed"


class SolverError(TaskRunnerError):
    """Raised when the selected solver cannot produce a candidate workspace."""

    code = "solver_failed"


class PatchApplicationError(TaskRunnerError):
    """Raised when a frozen solver patch cannot be applied completely."""

    code = "solver_patch_rejected"
