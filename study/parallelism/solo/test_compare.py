import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import compare
import quota
import timing


def run_data(*intervals, **changes):
    return dict({"wall_s": 10, "first_pass": True, "status": "accepted",
                 "timeline": [{"start_s": a, "end_s": b} for a, b in intervals]},
                **changes)


def source(**changes):
    return dict({"agent": "codex", "billing": "subscription", "attempts": 3},
                **changes)


class TimingTests(unittest.TestCase):
    def test_touching_and_zero(self):
        self.assertEqual(timing.summarize(run_data((4, 6), (4, 4), (1, 4), (9, 9))), {
            "wall_s": 10, "first_pass": True, "status": "accepted",
            "attempts": 4, "work_s": 5, "busy_s": 5, "parallel_s": 0,
            "peak": 1, "tail_s": 1,
        })

    def test_triple_overlap(self):
        result = timing.summarize(run_data((2, 7), (3, 6), (0, 5), (8, 9)))
        self.assertEqual([result[k] for k in ("work_s", "busy_s", "parallel_s", "peak")],
                         [14, 8, 4, 3])

    def test_empty(self):
        result = timing.summarize(run_data(wall_s=1.23456))
        self.assertEqual(result["wall_s"], 1.23456)
        self.assertEqual(result["tail_s"], 1.235)
        for key in ("peak", "attempts", "work_s", "busy_s", "parallel_s"):
            self.assertEqual(result[key], 0)

    def test_invalid_time(self):
        for value in (False, True, -1, 10**12 + 1, "1", None, float("nan"), float("inf")):
            for data in (run_data(wall_s=value), run_data((value, 2)), run_data((0, value))):
                with self.assertRaises(ValueError):
                    timing.summarize(data)

    def test_invalid_structure(self):
        for data in (None, {}, run_data(wall_s=0), run_data((2, 1)), run_data((1, 11)),
                     run_data(first_pass=1), run_data(status=[]), run_data(timeline={}),
                     run_data(timeline=[{}]), run_data(timeline=[None])):
            with self.assertRaises(ValueError):
                timing.summarize(data)


class QuotaTests(unittest.TestCase):
    def test_separate_partial_and_missing(self):
        item = source(observed={"cost": 0, "quota_used_pct": 142.12345, "private": 1},
                      samples={"cost": 2, "quota_used_pct": 3})
        self.assertEqual(quota.sources({"usage": [item, source(), item]}), [
            source(metrics={"cost": {"value": 0, "samples": 2, "complete": False},
                            "quota_used_pct": {"value": 142.12345, "samples": 3,
                                               "complete": True}}),
            source(metrics={}),
            source(metrics={"cost": {"value": 0, "samples": 2, "complete": False},
                            "quota_used_pct": {"value": 142.12345, "samples": 3,
                                               "complete": True}}),
        ])
        self.assertEqual(quota.sources({}), [])

    def test_labels_and_tokens(self):
        for agent, billing in zip(("codex", "kimi", "cursor", "opencode2", "coordinator"),
                                  ("subscription", "local", "current", "metered", "unknown")):
            tokens = {"input_tokens": 10**12, "output_tokens": 1, "cache_tokens": 0}
            item = source(agent=agent, billing=billing, observed=tokens,
                          samples=dict.fromkeys(tokens, 3))
            self.assertEqual(quota.sources({"usage": [item]}), [
                source(agent=agent, billing=billing, metrics={
                    k: {"value": v, "samples": 3, "complete": True} for k, v in tokens.items()
                })])

    def test_invalid_usage(self):
        for item in (None, {}, source(agent=""), source(billing=1), source(attempts=True),
                     source(attempts=10**12 + 1), source(observed=[]), source(samples=None),
                     source(observed={"cost": 0}), source(samples={"cost": 1})):
            with self.assertRaises(ValueError):
                quota.sources({"usage": [item]})
        for data in (None, {"usage": None}):
            with self.assertRaises(ValueError):
                quota.sources(data)

    def test_invalid_metrics(self):
        for value, count in ((0.0, 1), (True, 1), (-1, 1), (10**12 + 1, 1), (1, True),
                             (1, 0), (1, 4), (1, 1.0)):
            item = source(observed={"input_tokens": value}, samples={"input_tokens": count})
            with self.assertRaises(ValueError):
                quota.sources({"usage": [item]})


class ComparisonTests(unittest.TestCase):
    def test_precision_rework_and_privacy(self):
        a = run_data((2, 3), (0, 1), first_pass=False, account="private",
                     usage=[source(agent="private", billing="private")])
        b = run_data(wall_s=9.9996)
        original = copy.deepcopy((a, b))
        result = compare.compare(a, b)
        self.assertEqual((a, b), original)
        self.assertEqual(result, {
            "before": dict(timing.summarize(a), sources=[
                source(agent="other", billing="other", metrics={})]),
            "after": dict(timing.summarize(b), sources=[]),
            "accepted": True, "speedup": 1, "saved_s": 0, "saved_pct": 0.004,
        })
        self.assertNotIn("private", json.dumps(result))

    def test_slowdown(self):
        result = compare.compare(run_data(), run_data(wall_s=15))
        self.assertEqual((result["speedup"], result["saved_s"], result["saved_pct"]),
                         (0.667, -5, -50))

    def test_unaccepted(self):
        for pair in (("defect", "accepted"), ("accepted", "aborted"), ("aborted", "defect")):
            result = compare.compare(*(run_data(status=s) for s in pair))
            self.assertIs(result["accepted"], False)
            for key in ("saved_s", "saved_pct", "speedup"):
                self.assertIsNone(result[key])


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)
        self.a = self.cwd / "PRIVATE_A.json"
        self.b = self.cwd / "PRIVATE_B.json"
        self.before = run_data(account="PRIVATE", usage=[
            source(agent="PRIVATE", billing="PRIVATE", observed={"cost": 27.25},
                   samples={"cost": 2})])
        self.after = run_data(wall_s=5)
        self.a.write_text(json.dumps(self.before), encoding="utf-8")
        self.b.write_text(json.dumps(self.after), encoding="utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", Path(__file__).resolve().with_name("compare.py"),
                               *args], cwd=self.cwd, capture_output=True, encoding="utf-8")

    def test_success(self):
        proc = self.cli(self.a, self.b)
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        self.assertEqual(json.loads(proc.stdout), compare.compare(self.before, self.after))
        self.assertNotIn("PRIVATE", proc.stdout)

    def test_markdown(self):
        for status in ("accepted", "defect"):
            self.b.write_text(json.dumps(run_data(status=status)), encoding="utf-8")
            proc = self.cli(self.a, self.b, "--markdown")
            self.assertEqual((proc.returncode, proc.stderr), (0, ""))
            self.assertTrue(proc.stdout.startswith("# Сравнение запусков"))
            self.assertEqual("Нет сравнения" in proc.stdout, status == "defect")
            self.assertIn("cost", proc.stdout)
            self.assertRegex(proc.stdout, r"2\s*/\s*3")
            self.assertNotIn("PRIVATE", proc.stdout)

    def check_failure(self, *args):
        proc = self.cli(*args)
        self.assertEqual((proc.returncode, proc.stdout), (2, ""))
        self.assertTrue(proc.stderr.strip())
        for text in ("PRIVATE", "Traceback", str(self.cwd)):
            self.assertNotIn(text, proc.stderr)

    def test_errors(self):
        self.check_failure()
        self.check_failure(self.a, self.b, "--PRIVATE")
        self.check_failure(self.a, self.cwd / "PRIVATE_missing")
        for data in (b"PRIVATE{", b'{"PRIVATE":42}', b"\xff"):
            self.b.write_bytes(data)
            self.check_failure(self.a, self.b, "--markdown")
