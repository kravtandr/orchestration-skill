import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import audit


class AuditTests(unittest.TestCase):
    def write(self, directory, name, content):
        path = Path(directory, name)
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(content)

    def test_numeric_versions_crlf_repeats_and_repeated_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            self.write(
                directory,
                "A-one.log",
                "# comment\r\n\r\nraven|2|old\r\nraven|000000009|nine\r\n"
                "raven|010|new\r\nraven|10|new\r\nRaven|99|other\r\n",
            )
            self.write(
                directory,
                "B-one.log",
                "old|oldpool|1\r\nnew|pool|012\r\nother|otherpool|0\r\n",
            )
            self.write(
                directory,
                "C-one.log",
                "pool|2|10|early\r\npool|010|20|final\r\npool|9|99|middle\r\n",
            )
            self.assertEqual(
                audit.audit(directory, ["raven", "raven"]),
                {"raven": ["new", "pool", "final", 68]},
            )

    def test_missing_latest_links_never_fall_back(self):
        with tempfile.TemporaryDirectory() as directory:
            self.write(
                directory,
                "A-main.log",
                "raven|1|old\nraven|2|new\nharbor|1|hold\nharbor|2|hnew\n"
                "unknown|1|missing\n",
            )
            self.write(directory, "B-main.log", "old|oldpool|1\nhnew|hpool|2\n")
            self.write(
                directory,
                "C-main.log",
                "oldpool|1|1|oldworker\nhold|1|1|oldworker\n",
            )
            self.assertEqual(
                audit.audit(directory, ["raven", "harbor", "unknown", "absent"]),
                {"raven": None, "harbor": None, "unknown": None, "absent": None},
            )

    def test_malformed_records_and_unrelated_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            self.write(
                directory,
                "A-valid.log",
                "raven|7|good\n"
                "raven|8|bad build\nraven|0000000000|huge\nraven|9\n"
                "raven|10|bad|extra\n raven|11|spaced\n",
            )
            self.write(directory, "A-unrelated.LOG", "raven|99|wrong\n")
            self.write(directory, "B-valid.log", "good|pool|10|extra\n")
            self.write(directory, "B-second.log", "good|pool|010\n")
            self.write(
                directory,
                "C-valid.log",
                "pool|3|101|invalid\npool|4|20|bad worker\n"
                "pool|5|30|right\npool|0000000000|0|huge\n",
            )
            self.write(directory, "D-valid.log", "ignored\n")
            nested = Path(directory, "A-nested.log")
            nested.mkdir()
            self.write(nested, "A-inner.log", "raven|99|nested\n")
            os.symlink(Path(directory, "A-valid.log"), Path(directory, "A-link.log"))
            self.assertEqual(
                audit.audit(directory, ["raven"]),
                {"raven": ["good", "pool", "right", 60]},
            )

    def test_availability_is_clamped_at_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            self.write(directory, "A-a.log", "raven|1|build\n")
            self.write(directory, "B-a.log", "build|pool|90\n")
            self.write(directory, "C-a.log", "pool|0|20|worker\n")
            self.assertEqual(
                audit.audit(directory, ["raven"]),
                {"raven": ["build", "pool", "worker", 0]},
            )

    def test_cli_from_another_directory_with_read_only_inputs(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as cwd:
            self.write(directory, "A-a.log", "raven|1|build\n")
            self.write(directory, "B-a.log", "build|pool|5\n")
            self.write(directory, "C-a.log", "pool|1|15|worker\n")
            os.chmod(directory, 0o555)
            try:
                completed = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        str(Path(__file__).with_name("audit.py")),
                        directory,
                        "raven",
                        "raven",
                    ],
                    cwd=cwd,
                    check=True,
                    capture_output=True,
                    text=True,
                )
            finally:
                os.chmod(directory, 0o755)
            self.assertEqual(completed.stderr, "")
            self.assertEqual(
                json.loads(completed.stdout),
                {"raven": ["build", "pool", "worker", 80]},
            )
            self.assertEqual(completed.stdout.count("\n"), 1)


if __name__ == "__main__":
    unittest.main()
