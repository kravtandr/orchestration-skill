import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from audit import audit


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.logs = self.root / "logs"
        self.logs.mkdir()

    def write(self, name, data):
        (self.logs / name).write_bytes(data.encode())

    def test_cli_unordered_shared_joins(self):
        self.write("A-z.log", "X|000000010|b-1\r\nx|0|b2\nY|0|b-1\n")
        self.write("A-a.log", "X|9|old\nX|10|b-1\nxx|3|b2")
        self.write("B-.log", "b-1|P_1|000000007\nb2|P_1|100\nb2|P_1|100")
        self.write("C-2.log", "P_1|10|31|w\r\n")
        self.write("C-1.log", "P_1|9|1|wrong\nP_1|11|101|invalid")
        proc = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve().with_name("audit.py")),
             "logs", "X", "x", "X", "Y", "missing"],
            cwd=self.root, check=True, capture_output=True, text=True)
        shared = ["b-1", "P_1", "w", 62]
        self.assertEqual(json.loads(proc.stdout), {
            "X": shared, "Y": shared, "x": ["b2", "P_1", "w", 0], "missing": None
        })

    def test_missing_links_never_fall_back(self):
        empty = {"s": None, "t": None}
        self.assertEqual(audit(self.logs, empty), empty)
        self.write("A-0.log", "s|0|ok\ns|1|missing\nt|1|other\nt|0|ok")
        self.write("B-0.log", "ok|p|0\nother|P|1\nmissing|p|101")
        self.assertEqual(audit(self.logs, empty), empty)
        self.write("C-0.log", "p|0|0|w")
        self.assertEqual(audit(self.logs, empty), empty)

    def test_exact_grammar_and_file_scope(self):
        self.write("A-good.log", "\n#s|2|bad\ns|0|ok\ns|١|bad\ns|+2|bad\n"
                   "s|0000000001|bad\ns|1|bad.\ns|2|bad \ns|2|bad|extra\ns|3|bad\r")
        self.write("B-good.log", "ok|p|0\rok|p|1\nok|p|000000000\n")
        self.write("C-good.log", "p|0|100|w\np|1|1|\np|2|-1|bad\np|3| 1|bad")
        for filename in ("a-x.log", "A-x.LOG", "A-x.log.old", "A.log"):
            self.write(filename, "s|99|bad")
        (self.logs / "A-dir.log").mkdir()
        self.write("A-dir.log/A-nested.log", "s|99|bad")
        (self.logs / "A-link.log").symlink_to("a-x.log")
        self.assertEqual(audit(self.logs, ["s"]), {"s": ["ok", "p", "w", 0]})
