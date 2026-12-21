"""Contract tests for the offline run-comparison bundle.

Run from the bundle directory: python3 -B -m unittest test_compare
Only the public interface (timing.summarize, quota.sources, compare.compare
and the compare.py CLI) is exercised, with synthetic data only.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import compare
import quota
import timing

BUNDLE = Path(__file__).resolve().parent


def run(wall_s=10, status="accepted", first_pass=True, timeline=None, usage=None):
    data = {"wall_s": wall_s, "status": status, "first_pass": first_pass,
            "timeline": [] if timeline is None else timeline}
    if usage is not None:
        data["usage"] = usage
    return data


def item(start_s, end_s):
    return {"start_s": start_s, "end_s": end_s}


def source(agent="codex", billing="metered", attempts=3, observed=None, samples=None):
    entry = {"agent": agent, "billing": billing, "attempts": attempts}
    if observed is not None:
        entry["observed"] = observed
    if samples is not None:
        entry["samples"] = samples
    return entry


class TimingTest(unittest.TestCase):
    def test_summarize_empty_timeline(self):
        out = timing.summarize(run(wall_s=8, timeline=[]))
        self.assertEqual(out["wall_s"], 8)
        self.assertEqual(out["status"], "accepted")
        self.assertIs(out["first_pass"], True)
        self.assertEqual(out["attempts"], 0)
        self.assertEqual(out["work_s"], 0)
        self.assertEqual(out["busy_s"], 0)
        self.assertEqual(out["parallel_s"], 0)
        self.assertEqual(out["peak"], 0)
        self.assertEqual(out["tail_s"], 8)

    def test_touching_intervals_do_not_overlap(self):
        out = timing.summarize(run(wall_s=10, timeline=[item(0, 5), item(5, 10)]))
        self.assertEqual(out["attempts"], 2)
        self.assertEqual(out["work_s"], 10)
        self.assertEqual(out["busy_s"], 10)
        self.assertEqual(out["parallel_s"], 0)
        self.assertEqual(out["peak"], 1)
        self.assertEqual(out["tail_s"], 0)

    def test_triple_overlap_counts_time_once(self):
        out = timing.summarize(
            run(wall_s=5, timeline=[item(0, 3), item(1, 4), item(2, 5)]))
        self.assertEqual(out["attempts"], 3)
        self.assertEqual(out["work_s"], 9)
        self.assertEqual(out["busy_s"], 5)
        # >=2 active from 1 to 3; the triple-overlap stretch counts once.
        self.assertEqual(out["parallel_s"], 3)
        self.assertEqual(out["peak"], 3)

    def test_zero_length_intervals(self):
        out = timing.summarize(run(wall_s=5, timeline=[item(0, 5), item(2, 2)]))
        self.assertEqual(out["attempts"], 2)
        self.assertEqual(out["work_s"], 5)
        self.assertEqual(out["busy_s"], 5)
        self.assertEqual(out["peak"], 1)
        alone = timing.summarize(run(wall_s=5, timeline=[item(3, 3)]))
        self.assertEqual(alone["attempts"], 1)
        self.assertEqual(alone["peak"], 0)
        self.assertEqual(alone["work_s"], 0)

    def test_timeline_order_does_not_matter(self):
        ordered = timing.summarize(run(wall_s=10, timeline=[item(0, 4), item(6, 9)]))
        shuffled = timing.summarize(run(wall_s=10, timeline=[item(6, 9), item(0, 4)]))
        self.assertEqual(ordered, shuffled)

    def test_invalid_run_shapes(self):
        bad = [
            run(wall_s=True), run(wall_s="10"), run(wall_s=0), run(wall_s=-1),
            run(wall_s=float("nan")), run(wall_s=float("inf")),
            run(status="ok"), run(status=None),
            run(first_pass=1), run(first_pass="yes"),
            {"wall_s": 5, "status": "accepted", "first_pass": True},
            {"wall_s": 5, "status": "accepted", "timeline": []},
            run(timeline="none"), run(timeline=[item(0, 2), "x"]),
            run(timeline=[item(2, 1)]), run(timeline=[item(0, 11)]),
            run(timeline=[item(-1, 2)]), run(timeline=[{"start_s": 0, "end_s": True}]),
        ]
        for data in bad:
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    timing.summarize(data)


class QuotaTest(unittest.TestCase):
    def test_missing_usage_is_empty_list(self):
        self.assertEqual(quota.sources(run()), [])
        self.assertEqual(quota.sources(run(usage=[])), [])

    def test_invalid_usage_entries_raise(self):
        bad = [
            "x", {}, [1],
            [{"billing": "metered", "attempts": 1}],
            [{"agent": "", "billing": "metered", "attempts": 1}],
            [{"agent": "codex", "billing": "", "attempts": 1}],
            [{"agent": 5, "billing": "metered", "attempts": 1}],
            [{"agent": "codex", "billing": "metered"}],
            [{"agent": "codex", "billing": "metered", "attempts": 0}],
            [{"agent": "codex", "billing": "metered", "attempts": True}],
            [{"agent": "codex", "billing": "metered", "attempts": 1.5}],
            [{"agent": "codex", "billing": "metered", "attempts": 10**12 + 1}],
            [{"agent": "codex", "billing": "metered", "attempts": 2, "observed": {"cost": 1}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2, "samples": {"cost": 1}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2, "observed": [], "samples": {}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2, "observed": {}, "samples": 5}],
            [{"agent": "codex", "billing": "metered", "attempts": 2,
              "observed": {"cost": True}, "samples": {"cost": 1}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2,
              "observed": {"cost": -1}, "samples": {"cost": 1}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2,
              "observed": {"cost": 10**12 + 1}, "samples": {"cost": 1}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2,
              "observed": {"cost": float("nan")}, "samples": {"cost": 1}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2,
              "observed": {"input_tokens": 1.5}, "samples": {"input_tokens": 1}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2,
              "observed": {"cost": 1}, "samples": {"cost": 0}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2,
              "observed": {"cost": 1}, "samples": {"cost": 3}}],
            [{"agent": "codex", "billing": "metered", "attempts": 2,
              "observed": {"cost": 1}, "samples": {"cost": 1.5}}],
        ]
        for usage in bad:
            with self.subTest(usage=usage):
                with self.assertRaises(ValueError):
                    quota.sources(run(usage=usage))

    def test_unknown_values_become_other(self):
        out = quota.sources(run(usage=[source(agent="claude", billing="prepaid")]))
        self.assertEqual(out, [{"agent": "other", "billing": "other",
                                "attempts": 3, "metrics": {}}])
        known = quota.sources(run(usage=[source(agent="coordinator", billing="subscription")]))
        self.assertEqual(known[0]["agent"], "coordinator")
        self.assertEqual(known[0]["billing"], "subscription")

    def test_metric_pairs_and_complete_flag(self):
        out = quota.sources(run(usage=[source(
            attempts=2,
            observed={"cost": 1.25, "input_tokens": 10},
            samples={"cost": 1, "input_tokens": 2})]))
        entry = out[0]
        self.assertEqual(set(entry), {"agent", "billing", "attempts", "metrics"})
        metrics = entry["metrics"]
        self.assertEqual(set(metrics), {"cost", "input_tokens"})
        self.assertEqual(metrics["cost"], {"value": 1.25, "samples": 1, "complete": False})
        self.assertEqual(metrics["input_tokens"], {"value": 10, "samples": 2, "complete": True})

    def test_partial_and_missing_metrics(self):
        out = quota.sources(run(usage=[source(attempts=5)]))
        self.assertEqual(out[0]["metrics"], {})
        out = quota.sources(run(usage=[source(
            observed={"quota_used_pct": 60}, samples={"quota_used_pct": 1})]))
        self.assertEqual(set(out[0]["metrics"]), {"quota_used_pct"})
        self.assertFalse(out[0]["metrics"]["quota_used_pct"]["complete"])
        out = quota.sources(run(usage=[source(
            observed={"cost": 0}, samples={"cost": 1})]))
        self.assertEqual(out[0]["metrics"]["cost"]["value"], 0)
        out = quota.sources(run(usage=[source(
            observed={"cost": 1, "unknown": 9}, samples={"cost": 1, "unknown": 9})]))
        self.assertEqual(set(out[0]["metrics"]), {"cost"})

    def test_identical_sources_are_not_combined(self):
        entry = source(agent="codex", billing="metered", attempts=2,
                       observed={"cost": 1}, samples={"cost": 2})
        out = quota.sources(run(usage=[dict(entry), dict(entry)]))
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0], out[1])
        two = quota.sources(run(usage=[
            source(observed={"quota_used_pct": 60}, samples={"quota_used_pct": 1}),
            source(agent="kimi", observed={"quota_used_pct": 70}, samples={"quota_used_pct": 1})]))
        self.assertEqual([e["metrics"]["quota_used_pct"]["value"] for e in two], [60, 70])

    def test_extra_fields_ignored(self):
        entry = source(observed={"cost": 2}, samples={"cost": 2})
        entry["account"] = "sk-secret"
        entry["notes"] = "raw text"
        out = quota.sources(run(usage=[entry]))
        self.assertEqual(set(out[0]), {"agent", "billing", "attempts", "metrics"})
        self.assertEqual(out[0]["metrics"]["cost"]["value"], 2)


class CompareTest(unittest.TestCase):
    def test_both_accepted_computes_comparison(self):
        before = run(wall_s=7, timeline=[item(0, 7)], first_pass=True)
        after = run(wall_s=3, timeline=[item(0, 3)], first_pass=False,
                    usage=[source(observed={"cost": 1.25}, samples={"cost": 2})])
        out = compare.compare(before, after)
        self.assertEqual(set(out), {"before", "after", "accepted",
                                     "speedup", "saved_s", "saved_pct"})
        self.assertTrue(out["accepted"])
        expected_keys = set(timing.summarize(before)) | {"sources"}
        self.assertEqual(set(out["before"]), expected_keys)
        self.assertEqual(set(out["after"]), expected_keys)
        self.assertEqual(out["before"]["sources"], quota.sources(before))
        self.assertEqual(out["after"]["sources"], quota.sources(after))
        self.assertIs(out["before"]["first_pass"], True)
        self.assertIs(out["after"]["first_pass"], False)
        self.assertEqual(out["speedup"], round(7 / 3, 3))
        self.assertEqual(out["saved_s"], 4)
        self.assertEqual(out["saved_pct"], round(100 * 4 / 7, 3))

    def test_unaccepted_pairs_have_no_comparison(self):
        for b_status, a_status in [("defect", "accepted"),
                                    ("accepted", "aborted"),
                                    ("defect", "defect")]:
            with self.subTest(before=b_status, after=a_status):
                out = compare.compare(run(status=b_status), run(status=a_status))
                self.assertFalse(out["accepted"])
                self.assertIsNone(out["speedup"])
                self.assertIsNone(out["saved_s"])
                self.assertIsNone(out["saved_pct"])
        out = compare.compare(run(first_pass=False), run(first_pass=True))
        self.assertTrue(out["accepted"])
        self.assertIsNotNone(out["speedup"])
        self.assertFalse(out["before"]["first_pass"])

    def test_slowdown_stays_negative(self):
        out = compare.compare(run(wall_s=2), run(wall_s=5))
        self.assertTrue(out["accepted"])
        self.assertLess(out["speedup"], 1)
        self.assertEqual(out["saved_s"], -3)
        self.assertLess(out["saved_pct"], 0)

    def test_rounding_only_on_final_values(self):
        out = compare.compare(run(wall_s=1), run(wall_s=3))
        self.assertEqual(out["speedup"], round(1 / 3, 3))
        self.assertEqual(out["speedup"], 0.333)
        self.assertEqual(out["saved_s"], -2)
        self.assertEqual(out["saved_pct"], -200.0)

    def test_compare_does_not_mutate_inputs(self):
        before = run(wall_s=7, timeline=[item(0, 7)], usage=[source()])
        after = run(wall_s=3, timeline=[item(0, 3)])
        snapshot = json.dumps([before, after], sort_keys=True)
        compare.compare(before, after)
        self.assertEqual(json.dumps([before, after], sort_keys=True), snapshot)

    def test_compare_rejects_invalid_runs(self):
        with self.assertRaises(ValueError):
            compare.compare(run(wall_s=-1), run())
        with self.assertRaises(ValueError):
            compare.compare(run(), run(status="ok"))
        with self.assertRaises(ValueError):
            compare.compare(run(), run(usage=[source(agent="")]))

    def test_no_source_identifiers_reach_output(self):
        secret = "sk-live-secret-token"
        before = run(wall_s=10, usage=[source(agent=secret, billing=secret)])
        after = run(wall_s=5)
        out = compare.compare(before, after)
        self.assertNotIn(secret, json.dumps(out))
        self.assertEqual(out["before"]["sources"][0]["agent"], "other")
        self.assertEqual(out["before"]["sources"][0]["billing"], "other")


class CliTest(unittest.TestCase):
    def write_raw(self, directory, name, text):
        path = Path(directory) / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def write(self, directory, name, data):
        return self.write_raw(directory, name, json.dumps(data))

    def run_cli(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, "-B", str(BUNDLE / "compare.py"), *args],
            capture_output=True, text=True, cwd=cwd or str(BUNDLE))

    def test_cli_json_success_matches_function(self):
        before_obj = run(wall_s=7, timeline=[item(0, 7)])
        after_obj = run(wall_s=3, timeline=[item(0, 3)],
                        usage=[source(observed={"cost": 0.5}, samples={"cost": 1})])
        with tempfile.TemporaryDirectory() as tmp:
            before = self.write(tmp, "before.json", before_obj)
            after = self.write(tmp, "after.json", after_obj)
            names_before = sorted(os.listdir(tmp))
            proc = self.run_cli(before, after, cwd=tmp)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stderr, "")
            self.assertEqual(sorted(os.listdir(tmp)), names_before)
            payload = json.loads(proc.stdout)
        self.assertEqual(set(payload), {"before", "after", "accepted",
                                        "speedup", "saved_s", "saved_pct"})
        self.assertEqual(payload, compare.compare(before_obj, after_obj))

    def test_cli_markdown_success_and_privacy(self):
        secret = "sk-live-secret-token"
        with tempfile.TemporaryDirectory() as tmp:
            before = self.write(tmp, "before.json", run(
                wall_s=10, timeline=[item(0, 10)],
                usage=[source(agent=secret, billing=secret,
                              observed={"cost": 1.5}, samples={"cost": 1})]))
            after = self.write(tmp, "after.json", run(wall_s=4, timeline=[item(0, 4)]))
            proc = self.run_cli(before, after, "--markdown", cwd=tmp)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, "")
        self.assertIn("# Сравнение запусков", proc.stdout)
        self.assertNotIn(secret, proc.stdout)
        self.assertNotIn(tmp, proc.stdout + proc.stderr)
        self.assertNotIn("before.json", proc.stdout)

    def test_cli_markdown_reports_unaccepted_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = self.write(tmp, "before.json", run(status="defect"))
            after = self.write(tmp, "after.json", run(status="accepted"))
            proc = self.run_cli(before, after, "--markdown", cwd=tmp)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, "")
        self.assertIn("# Сравнение запусков", proc.stdout)
        self.assertIn("Нет сравнения", proc.stdout)
        self.assertNotIn(tmp, proc.stdout)

    def test_cli_rejects_bad_input_and_invocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = self.write(tmp, "run.json", run())
            good2 = self.write(tmp, "run2.json", run(wall_s=4))
            broken = self.write_raw(tmp, "broken.json", '{"secret": "zz-top-secret"')
            invalid = self.write(tmp, "invalid.json", run(wall_s=-5))
            missing = str(Path(tmp) / "missing.json")
            cases = [
                ([missing, good], [missing]),
                ([broken, good], [broken, "zz-top-secret"]),
                ([invalid, good], [invalid]),
                ([], []),
                ([good], [good]),
                ([good, good2, "--nope"], ["--nope"]),
            ]
            for args, forbidden in cases:
                with self.subTest(args=args):
                    proc = self.run_cli(*args, cwd=tmp)
                    self.assertEqual(proc.returncode, 2)
                    self.assertEqual(proc.stdout, "")
                    self.assertNotEqual(proc.stderr, "")
                    self.assertNotIn("Traceback", proc.stderr)
                    for text in [tmp] + forbidden:
                        self.assertNotIn(text, proc.stderr)


if __name__ == "__main__":
    unittest.main()