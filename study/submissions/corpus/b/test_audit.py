"""Self-contained unit tests for audit.py.

Run from this directory:
    python3 -B -m unittest test_audit

Every test builds its own tiny corpus in a temporary directory; none of
them touch the repository's inputs/ or leave persistent files behind.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import audit

AUDIT_PY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit.py")


class AuditTestCase(unittest.TestCase):
    """Base class providing a fresh scratch dir and a shard writer."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def write(self, name, lines, crlf=False, mkdir=False):
        """Write one shard (or nested file) with LF or CRLF endings."""
        path = os.path.join(self.dir, name)
        if mkdir:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        eol = "\r\n" if crlf else "\n"
        with open(path, "w", encoding="utf-8", newline="") as handle:
            for line in lines:
                handle.write(line + eol)
        return path

    def run_cli(self, args, cwd):
        """Run audit.py as a subprocess from an unrelated working directory."""
        proc = subprocess.run(
            [sys.executable, "-B", AUDIT_PY] + list(args),
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        return proc


class JoinTests(AuditTestCase):
    def test_full_join_chain(self):
        self.write("A-0.log", ["svc-a|1|bld-old", "svc-a|2|bld-new"])
        self.write("B-0.log", ["bld-new|pool-9|30"])
        self.write("C-0.log", ["pool-9|4|25|wkr-1"])
        self.assertEqual(
            audit.audit(self.dir, ["svc-a"]),
            {"svc-a": ["bld-new", "pool-9", "wkr-1", 45]},
        )

    def test_highest_numeric_revision_not_lexicographic(self):
        self.write("A-0.log", ["svc|9|bld-9", "svc|010|bld-10", "svc|2|bld-2"])
        self.write("B-0.log", ["bld-10|pool-x|0", "bld-9|pool-y|0", "bld-2|pool-z|0"])
        self.write("C-0.log", ["pool-x|1|1|wkr-x"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": ["bld-10", "pool-x", "wkr-x", 99]})

    def test_highest_numeric_epoch_not_lexicographic(self):
        self.write("A-0.log", ["svc|1|bld-1"])
        self.write("B-0.log", ["bld-1|pool-1|10"])
        self.write("C-0.log", ["pool-1|9|50|wkr-old", "pool-1|010|60|wkr-new", "pool-1|100|70|wkr-huge"])
        # epoch "010" == 10 == "10": numeric, not textual; 100 is the real max.
        # slack = 100 - used(70) - reserve(10) = 20.
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": ["bld-1", "pool-1", "wkr-huge", 20]})

    def test_zero_revision_and_epoch_are_valid(self):
        self.write("A-0.log", ["svc|0|bld-0"])
        self.write("B-0.log", ["bld-0|pool-0|0"])
        self.write("C-0.log", ["pool-0|0|0|wkr-0"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": ["bld-0", "pool-0", "wkr-0", 100]})

    def test_records_split_across_many_shards_in_any_order(self):
        self.write("A-0.log", ["svc|7|bld-mid", "svc|3|bld-low"])
        self.write("A-1.log", ["svc|007|bld-mid", "svc|9|bld-high"])
        self.write("B-0.log", ["bld-high|pool-h|20"])
        self.write("B-1.log", ["bld-mid|pool-m|20", "bld-low|pool-l|20"])
        self.write("C-0.log", ["pool-h|2|80|wkr-h"])
        self.write("C-1.log", ["pool-m|99|1|wkr-m", "pool-l|5|5|wkr-l"])
        # "007" ties numerically with "7" but carries the same build, so the
        # unique winner stays bld-high; order of shards must not matter.
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": ["bld-high", "pool-h", "wkr-h", 0]})

    def test_unrequested_records_never_leak_into_output(self):
        lines = ["svc-want|5|bld-w", "svc-want-legacy|5|bld-x"]
        lines += ["decoy-%03d|%d|bld-d%03d" % (i, i, i) for i in range(200)]
        self.write("A-0.log", lines)
        self.write("B-0.log", ["bld-w|pool-w|50"] + ["bld-d%03d|pool-d%03d|50" % (i, i) for i in range(200)])
        self.write("C-0.log", ["pool-w|1|40|wkr-w"] + ["pool-d%03d|1|1|wkr-d%03d" % (i, i) for i in range(200)])
        result = audit.audit(self.dir, ["svc-want"])
        self.assertEqual(list(result), ["svc-want"])
        self.assertEqual(result["svc-want"], ["bld-w", "pool-w", "wkr-w", 10])


class NullTests(AuditTestCase):
    def test_missing_service_is_null(self):
        self.write("A-0.log", ["svc-a|1|bld-1"])
        self.write("B-0.log", ["bld-1|pool-1|0"])
        self.write("C-0.log", ["pool-1|1|1|wkr-1"])
        self.assertEqual(audit.audit(self.dir, ["svc-a", "svc-missing"]),
                         {"svc-a": ["bld-1", "pool-1", "wkr-1", 99], "svc-missing": None})

    def test_no_fallback_to_older_revision_when_top_build_unbound(self):
        self.write("A-0.log", ["svc|5|bld-top", "svc|4|bld-old"])
        self.write("B-0.log", ["bld-old|pool-old|0"])
        self.write("C-0.log", ["pool-old|1|1|wkr-old"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": None})

    def test_missing_b_binding_is_null(self):
        self.write("A-0.log", ["svc|1|bld-1"])
        self.write("B-0.log", ["bld-other|pool-1|0"])
        self.write("C-0.log", ["pool-1|1|1|wkr-1"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": None})

    def test_missing_c_usage_is_null(self):
        self.write("A-0.log", ["svc|1|bld-1"])
        self.write("B-0.log", ["bld-1|pool-1|0"])
        self.write("C-0.log", ["pool-other|1|1|wkr-1"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": None})

    def test_missing_tables_are_empty(self):
        self.write("README.txt", ["svc|1|bld-1"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": None})

    def test_empty_directory_is_all_null(self):
        self.assertEqual(audit.audit(self.dir, ["svc", "other"]), {"svc": None, "other": None})

    def test_missing_directory_is_all_null(self):
        missing = os.path.join(self.dir, "no-such-dir")
        self.assertEqual(audit.audit(missing, ["svc"]), {"svc": None})

    def test_case_sensitive_matching(self):
        # Data for "Raven" must not satisfy a request for "raven" (and vice
        # versa); shard names are case-sensitive too.
        self.write("A-0.log", ["Raven|9|bld-upper"])
        self.write("B-0.log", ["bld-upper|pool-1|0"])
        self.write("C-0.log", ["pool-1|1|1|wkr-1"])
        self.write("a-1.log", ["raven|99|bld-lower-shard"])
        self.assertEqual(audit.audit(self.dir, ["raven", "Raven"]),
                         {"raven": None, "Raven": ["bld-upper", "pool-1", "wkr-1", 99]})
        # A shard named with a lowercase prefix must never be read.
        self.write("a-2.log", ["svc|99|bld-bad"])
        self.write("B-0.log", ["bld-upper|pool-1|0", "bld-bad|pool-bad|0"])
        self.write("C-0.log", ["pool-1|1|1|wkr-1", "pool-bad|9|9|wkr-bad"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": None})


class NoiseTests(AuditTestCase):
    def test_comments_blank_lines_and_unrelated_files_ignored(self):
        self.write("A-0.log", ["", "# a comment", "svc|2|bld-2", "#", "", "svc|1|bld-1"])
        self.write("B-0.log", ["# header", "bld-2|pool-2|10", ""])
        self.write("C-0.log", ["pool-2|3|20|wkr-2", "# trailer"])
        self.write("D-0.log", ["svc|999|bld-decoy"])
        self.write("A-0.txt", ["svc|999|bld-decoy"])
        self.write("A-0.log.bak", ["svc|999|bld-decoy"])
        self.write("AB-0.log", ["svc|999|bld-decoy"])
        self.write("x-A-0.log", ["svc|999|bld-decoy"])
        self.write("READY", ["not a shard"])
        self.write("sub/A-9.log", ["svc|999|bld-decoy"], mkdir=True)
        self.write("sub/B-9.log", ["bld-decoy|pool-decoy|0"], mkdir=True)
        self.write("sub/C-9.log", ["pool-decoy|99|99|wkr-decoy"], mkdir=True)
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": ["bld-2", "pool-2", "wkr-2", 70]})

    def test_malformed_records_ignored(self):
        bad_a = [
            "svc|1",                # too few fields
            "svc|1|bld|extra",      # too many fields
            "svc|abc|bld",          # non-digit revision
            "svc|1234567890|bld",   # ten digits
            "svc|1|",               # empty build
            "|1|bld",               # empty service
            "sv c|1|bld",           # space in identifier
            "sv.c|1|bld",           # dot in identifier
            "svc|1|bld+1",          # plus in identifier
            "sévice|1|bld",         # non-ASCII identifier
        ]
        bad_b = [
            "bld-good|pool-1|101",  # reserve above 100
            "bld-good|pool-1|-5",   # sign not allowed
            "bld-good|pool-1|1000", # value above 100
            "bld-good|pool-1|1e2",  # not decimal
            "bld-good||10",         # empty pool
            "bld-good|pool-1",      # too few fields
        ]
        bad_c = [
            "pool-1|1|101|wkr",     # used above 100
            "pool-1|1|2|wkr|extra", # too many fields
            "pool-1|1|2",           # too few fields
            "pool-1|x|2|wkr",       # non-digit epoch
            "pool-1|1|2|",          # empty worker
        ]
        self.write("A-0.log", bad_a + ["svc|1|bld-good"])
        self.write("B-0.log", bad_b + ["bld-good|pool-1|10"])
        # A malformed line that would win if (wrongly) accepted:
        self.write("C-0.log", ["pool-1|999|999|wkr-bad", "pool-1|2|20|wkr-good"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": ["bld-good", "pool-1", "wkr-good", 70]})

    def test_whitespace_is_not_trimmed(self):
        self.write("A-0.log", ["svc |1|bld-1", "svc|1| bld-1", " svc|1|bld-1", "svc|1|bld-1 "])
        self.write("B-0.log", [" bld-1|pool-1|10", "bld-1 |pool-1|10", "bld-1|pool-1| 10"])
        self.write("C-0.log", ["pool-1|1|10| wkr-1", "pool-1|1|10|wkr-1 "])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": None})

    def test_crlf_and_mixed_endings(self):
        self.write("A-0.log", ["svc|2|bld-2", "svc|1|bld-1"], crlf=True)
        self.write("B-0.log", ["bld-2|pool-2|15"])
        self.write("C-0.log", ["pool-2|3|25|wkr-2"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": ["bld-2", "pool-2", "wkr-2", 60]})

    def test_empty_shards_are_fine(self):
        self.write("A-0.log", [])
        self.write("B-0.log", [])
        self.write("C-0.log", [])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": None})

    def test_identical_repeats_allowed(self):
        one = ["svc|4|bld-4"]
        self.write("A-0.log", one * 3)
        self.write("A-1.log", one * 2)
        self.write("B-0.log", ["bld-4|pool-4|10"] * 4)
        self.write("C-0.log", ["pool-4|1|30|wkr-4"] * 2)
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": ["bld-4", "pool-4", "wkr-4", 60]})


class BoundTests(AuditTestCase):
    def test_reserve_and_used_bounds(self):
        rows = [
            # (reserve, used, expected slack)
            ("0", "0", 100),
            ("100", "0", 0),
            ("0", "100", 0),
            ("50", "50", 0),
            ("30", "69", 1),
            ("007", "099", 0),   # leading zeros: 7 + 99 = 106 -> clamp
        ]
        a_lines = []
        for i, (reserve, used, expected) in enumerate(rows):
            a_lines.append("svc-%d|1|bld-%d" % (i, i))
            self.write("B-%d.log" % i, ["bld-%d|pool-%d|%s" % (i, i, reserve)])
            self.write("C-%d.log" % i, ["pool-%d|1|%s|wkr-%d" % (i, used, i)])
        self.write("A-0.log", a_lines)
        services = ["svc-%d" % i for i in range(len(rows))]
        result = audit.audit(self.dir, services)
        for i, (_, _, expected) in enumerate(rows):
            self.assertEqual(result["svc-%d" % i][3], expected, "row %d" % i)
            self.assertIsInstance(result["svc-%d" % i][3], int)

    def test_slack_clamped_at_zero(self):
        self.write("A-0.log", ["svc|1|bld-1"])
        self.write("B-0.log", ["bld-1|pool-1|80"])
        self.write("C-0.log", ["pool-1|1|90|wkr-1"])
        self.assertEqual(audit.audit(self.dir, ["svc"]), {"svc": ["bld-1", "pool-1", "wkr-1", 0]})


class CliTests(AuditTestCase):
    def test_cli_single_json_object_exit_zero_from_any_cwd(self):
        self.write("A-0.log", ["svc-1|1|bld-1", "svc-1|2|bld-2"])
        self.write("B-0.log", ["bld-2|pool-2|10"])
        self.write("C-0.log", ["pool-2|1|20|wkr-2"])
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(lambda: os.rmdir(elsewhere))
        proc = self.run_cli([self.dir, "svc-2", "svc-1", "svc-1", "svc-3"], cwd=elsewhere)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # json.loads over the whole stdout proves there is exactly one JSON
        # object and nothing else on stdout.
        data = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(data, {
            "svc-2": None,
            "svc-1": ["bld-2", "pool-2", "wkr-2", 70],
            "svc-3": None,
        })
        self.assertEqual(list(data), ["svc-2", "svc-1", "svc-3"])  # first-request order, dups folded

    def test_cli_usage_error_without_dir(self):
        proc = self.run_cli([], cwd=self.dir)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, b"")

    def test_audit_never_writes_into_the_log_directory(self):
        self.write("A-0.log", ["svc|1|bld-1"])
        self.write("B-0.log", ["bld-1|pool-1|0"])
        self.write("C-0.log", ["pool-1|1|1|wkr-1"])
        before = sorted(os.listdir(self.dir))
        audit.audit(self.dir, ["svc"])
        after = sorted(os.listdir(self.dir))
        self.assertEqual(before, after)
        # ... and no __pycache__ or scratch files anywhere under the dir.
        for root, _dirs, files in os.walk(self.dir):
            self.assertEqual([f for f in files if f.endswith((".pyc", ".tmp", ".json"))], [])


if __name__ == "__main__":
    unittest.main()