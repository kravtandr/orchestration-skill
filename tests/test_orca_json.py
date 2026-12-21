import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import runtime


@patch("runtime.subprocess.run")
class OrcaJsonTest(unittest.TestCase):
    def test_success_returns_result(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, '{"ok":true,"result":["one"]}', "")
        self.assertEqual(runtime.orca("account", "list", timeout=7), ["one"])
        run.assert_called_once_with(
            runtime.command("account", "list"), text=True, capture_output=True, timeout=7
        )

    def test_malformed_json_hides_output(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "private-stdout", "private-stderr")
        with self.assertRaisesRegex(ValueError, "^Invalid Orca response for account list$"):
            runtime.orca("account", "list")

    def test_zero_exit_with_failed_response_only_reports_code(self, run):
        run.return_value = subprocess.CompletedProcess(
            [], 0, '{"ok":false,"error":{"code":"bad","message":"private-stdout"}}', "private-stderr"
        )
        with self.assertRaisesRegex(ValueError, "^account list: bad$"):
            runtime.orca("account", "list")

    def test_timeout_propagates_without_retry_or_output(self, run):
        run.side_effect = subprocess.TimeoutExpired(
            ["orca"], 3, output="private-stdout", stderr="private-stderr"
        )
        with self.assertRaises(subprocess.TimeoutExpired) as caught:
            runtime.orca("account", "list", timeout=3)
        run.assert_called_once()
        self.assertNotIn("private-stdout", str(caught.exception))
        self.assertNotIn("private-stderr", str(caught.exception))
