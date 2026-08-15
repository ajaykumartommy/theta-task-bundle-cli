import unittest
from pathlib import Path

from task_runner.errors import ConfigError
from task_runner.state import StateLayout


class StateLayoutTest(unittest.TestCase):
    def test_filesystem_root_is_rejected_with_a_stable_domain_error(self) -> None:
        with self.assertRaisesRegex(ConfigError, "cannot be a filesystem root"):
            StateLayout.from_path(Path("/"))


if __name__ == "__main__":
    unittest.main()
