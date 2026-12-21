import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import runtime


class RuntimeTest(unittest.TestCase):
    def test_environment(self):
        with patch.dict(os.environ, {"ORCA_CLI_COMMAND": "/path with spaces/orca"}):
            self.assertEqual(
                runtime.command("account", "list"),
                ["/path with spaces/orca", "account", "list", "--json"],
            )
            self.assertIn("--environment", runtime.command("agent", "installed"))

    def test_no_secrets(self):
        with patch("runtime.subprocess.run") as run:
            run.return_value.stdout = '{"ok":false,"error":{"code":"bad","token":"private"}}'
            with self.assertRaisesRegex(ValueError, "^account list: bad$"):
                runtime.orca("account", "list")
            run.assert_called_once()
