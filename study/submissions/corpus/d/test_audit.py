#!/usr/bin/env python3
"""Unit tests for the offline release audit."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
AUDIT = HERE / "audit.py"


def run_audit(directory: str, *services: str) -> dict:
    proc = subprocess.run(
        [sys.executable, "-B", str(AUDIT), directory, *services],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(proc.stdout)


class WriteLogs:
    def __init__(self, directory: str):
        self.directory = directory

    def write(self, name: str, *lines: str) -> None:
        path = os.path.join(self.directory, name)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            for line in lines:
                handle.write(line)
                handle.write("\n")


class AuditTests(unittest.TestCase):
    def test_highest_revision_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write("A-01.log", "alpha|2|b_low", "alpha|5|b_high")
            logs.write("B-01.log", "b_high|p1|10")
            logs.write("C-01.log", "p1|3|40|w1")
            self.assertEqual(
                run_audit(tmp, "alpha"),
                {"alpha": ["b_high", "p1", "w1", 50]},
            )

    def test_missing_link_is_null(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write("A-01.log", "beta|1|b1")
            self.assertEqual(run_audit(tmp, "beta"), {"beta": None})

    def test_revision_conflict_nulls_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write("A-01.log", "gamma|4|b_one", "gamma|4|b_two")
            logs.write("B-01.log", "b_one|p9|0", "b_two|p9|0")
            logs.write("C-01.log", "p9|1|0|w9")
            self.assertEqual(run_audit(tmp, "gamma"), {"gamma": None})

    def test_build_binding_conflict_nulls_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write("A-01.log", "delta|1|b55")
            logs.write("B-01.log", "b55|p10|5", "b55|p11|5")
            logs.write("C-01.log", "p10|2|20|w10", "p11|2|20|w11")
            self.assertEqual(run_audit(tmp, "delta"), {"delta": None})

    def test_epoch_conflict_nulls_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write("A-01.log", "eps|1|b7")
            logs.write("B-01.log", "b7|p77|8")
            logs.write("C-01.log", "p77|6|30|wA", "p77|6|31|wB")
            self.assertEqual(run_audit(tmp, "eps"), {"eps": None})

    def test_spare_floors_at_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write("A-01.log", "zeta|0|b0")
            logs.write("B-01.log", "b0|p0|60")
            logs.write("C-01.log", "p0|0|50|w0")
            self.assertEqual(
                run_audit(tmp, "zeta"),
                {"zeta": ["b0", "p0", "w0", 0]},
            )

    def test_ignore_comments_blank_and_malformed(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write(
                "A-00.log",
                "",
                "# comment",
                " svc|1|b1 ",
                "ok|1|b2",
                "ok|bad|b3",
                "ok|1",
                "ok|1|b4|extra",
            )
            logs.write("B-00.log", "b2|pool|5")
            logs.write("C-00.log", "pool|1|10|worker")
            self.assertEqual(
                run_audit(tmp, "ok"),
                {"ok": ["b2", "pool", "worker", 85]},
            )

    def test_exact_service_name_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write("A-01.log", "svc-123|9|bX", "svc|1|bY")
            logs.write("B-01.log", "bY|p1|0")
            logs.write("C-01.log", "p1|1|0|w1")
            self.assertEqual(
                run_audit(tmp, "svc"),
                {"svc": ["bY", "p1", "w1", 100]},
            )

    def test_collapses_repeated_service_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write("A-01.log", "dup|2|b1")
            logs.write("B-01.log", "b1|p1|0")
            logs.write("C-01.log", "p1|1|0|w1")
            out = run_audit(tmp, "dup", "dup", "dup")
            self.assertEqual(list(out.keys()), ["dup"])
            self.assertEqual(out["dup"][3], 100)

    def test_crlf_lines_are_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "A-01.log")
            with open(path, "wb") as handle:
                handle.write(b"svc|1|b1\r\n")
            logs = WriteLogs(tmp)
            logs.write("B-01.log", "b1|p1|0")
            logs.write("C-01.log", "p1|1|0|w1")
            self.assertEqual(
                run_audit(tmp, "svc"),
                {"svc": ["b1", "p1", "w1", 100]},
            )

    def test_unrelated_files_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = WriteLogs(tmp)
            logs.write("A-01.log", "svc|1|b1")
            logs.write("B-01.log", "b1|p1|0")
            logs.write("C-01.log", "p1|1|0|w1")
            logs.write("notes.txt", "not a log")
            logs.write("D-01.log", "ignored|1|x")
            sub = os.path.join(tmp, "nested")
            os.mkdir(sub)
            with open(os.path.join(sub, "A-99.log"), "w", encoding="utf-8") as handle:
                handle.write("svc|9|b9\n")
            self.assertEqual(
                run_audit(tmp, "svc"),
                {"svc": ["b1", "p1", "w1", 100]},
            )


if __name__ == "__main__":
    unittest.main()