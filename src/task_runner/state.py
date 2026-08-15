"""Deterministic locations for ignored local task-runner state."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from task_runner.errors import ConfigError


@dataclass(frozen=True)
class StateLayout:
    root: Path

    @classmethod
    def from_path(cls, path: Path) -> "StateLayout":
        root = path.expanduser().resolve()
        if root == Path(root.anchor):
            raise ConfigError("state directory cannot be a filesystem root")
        return cls(root=root)

    @property
    def database(self) -> Path:
        return self.root / "state.db"

    @property
    def temporary(self) -> Path:
        return self.root / "tmp"

    def task_build(self, task_id: str, build_fingerprint: str) -> Path:
        return self.root / "tasks" / task_id / build_fingerprint

    def command_artifacts(self, command_id: str) -> Path:
        return self.root / "commands" / command_id

    def validation_marker(self, task_id: str, validation_fingerprint: str) -> Path:
        return self.root / "tasks" / task_id / "validations" / (
            validation_fingerprint + ".json"
        )
