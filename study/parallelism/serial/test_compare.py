"""Contract tests for the offline run-comparison bundle.

Covers timing.summarize, quota.sources, compare.compare and the compare.py
CLI against the shared interface for Adaptive Orchestrator `team stats`
files. All data is synthetic. Run from the bundle directory:

    python3 -B -m unittest test_compare
"""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

import compare
import quota
import timing

BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))
COMPARE_PY = os.path.join(BUNDLE_DIR, "compare.py")

TIMING_KEYS = {
    "wall_s", "status", "first_pass", "attempts", "work_s",
    "busy_s", "parallel_s", "peak", "tail_s",
}
TOP_KEYS = {"before", "after", "accepted", "speedup", "saved_s", "saved_pct"}


def make_run(wall_s=10.0, status="accepted", first_pass=True, timeline=None):
    """A minimal valid run dict; timeline defaults to empty."""
    return {
        "wall_s": wall_s,
        "status": status,
        "first_pass": first_pass,
        "timeline": [] if timeline is None else timeline,
    }


def make_source(agent="codex", billing="subscription", attempts=2,
                observed=None, samples=None):
    item = {"agent": agent, "billing": billing, "attempts": attempts}
    if observed is not None:
        item["observed"] = observed
    if samples is not None:
        item["samples"] = samples
    return item


def run_with_usage(usage):
    run = make_run()
    run["usage"] = usage
    return run


def cli(args, cwd=None):
    return subprocess.run(
        [sys.executable, "-B", COMPARE_PY] + list(args),
        capture_output=True, text=True, cwd=cwd,
    )


def write_json(directory, name, payload):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    return path


class SummarizeTests(unittest.TestCase):
    def test_empty_timeline(self):
        run = make_run(wall_s=8.5, status="aborted", first_pass=False)
        result = timing.summarize(run)
        self.assertEqual(set(result), TIMING_KEYS)
        self.assertEqual(result["wall_s"], 8.5)
        self.assertEqual(result["status"], "aborted")
        self.assertFalse(result["first_pass"])
        self.assertEqual(result["attempts"], 0)
        self.assertEqual(result["work_s"], 0)
        self.assertEqual(result["busy_s"], 0)
        self.assertEqual(result["parallel_s"], 0)
        self.assertEqual(result["peak"], 0)
        self.assertEqual(result["tail_s"], 8.5)

    def test_touching_intervals_do_not_overlap(self):
        run = make_run(wall_s=10.0, timeline=[
            {"start_s": 0, "end_s": 5},
            {"start_s": 5, "end_s": 10},
        ])
        result = timing.summarize(run)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["work_s"], 10)
        self.assertEqual(result["busy_s"], 10)
        self.assertEqual(result["parallel_s"], 0)
        self.assertEqual(result["peak"], 1)
        self.assertEqual(result["tail_s"], 0)

    def test_triple_overlap_counted_once(self):
        run = make_run(wall_s=10.0, timeline=[
            {"start_s": 0, "end_s": 4},
            {"start_s": 1, "end_s": 6},
            {"start_s": 2, "end_s": 8},
        ])
        result = timing.summarize(run)
        self.assertEqual(result["attempts"], 3)
        self.assertEqual(result["work_s"], 15)
        self.assertEqual(result["busy_s"], 8)
        # active>=2 segments: [1,2)=1, [2,4)=2, [4,6)=2 -> 5; the triple
        # region [2,4) is counted once, not twice or thrice.
        self.assertEqual(result["parallel_s"], 5)
        self.assertEqual(result["peak"], 3)
        self.assertEqual(result["tail_s"], 2)

    def test_all_attempts_counted_including_zero_length(self):
        timeline = [{"start_s": 3, "end_s": 3}, {"start_s": 0, "end_s": 2}]
        result = timing.summarize(make_run(wall_s=5.0, timeline=timeline))
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["work_s"], 2)
        self.assertEqual(result["busy_s"], 2)
        self.assertEqual(result["parallel_s"], 0)
        self.assertEqual(result["peak"], 1)
        self.assertEqual(result["tail_s"], 2)
        # no order assumption: reversed timeline gives the same summary
        shuffled = timing.summarize(
            make_run(wall_s=5.0, timeline=list(reversed(timeline))))
        self.assertEqual(shuffled, result)

    def test_zero_length_only_timeline_keeps_peak_zero(self):
        result = timing.summarize(
            make_run(wall_s=5.0, timeline=[{"start_s": 3, "end_s": 3}]))
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(result["peak"], 0)
        self.assertEqual(result["work_s"], 0)
        self.assertEqual(result["busy_s"], 0)
        self.assertEqual(result["tail_s"], 2)

    def test_accepts_integer_numbers(self):
        result = timing.summarize(
            make_run(wall_s=10, timeline=[{"start_s": 0, "end_s": 10}]))
        self.assertEqual(result["work_s"], 10)
        self.assertEqual(result["tail_s"], 0)

    def test_summarize_rejects_invalid_shapes(self):
        bad_runs = {
            "not a dict": [],
            "wall_s missing": {
                "status": "accepted", "first_pass": True, "timeline": []},
            "status missing": {"wall_s": 10.0, "first_pass": True,
                               "timeline": []},
            "status unknown": make_run(status="done"),
            "first_pass not bool": make_run(first_pass=1),
            "timeline not list": make_run(timeline="[]"),
            "item not dict": make_run(timeline=[5]),
            "start_s missing": make_run(timeline=[{"end_s": 5}]),
            "end_s missing": make_run(timeline=[{"start_s": 0}]),
            "start > end": make_run(timeline=[{"start_s": 6, "end_s": 5}]),
            "end > wall_s": make_run(timeline=[{"start_s": 0, "end_s": 11}]),
        }
        for label, bad in bad_runs.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    timing.summarize(bad)

    def test_summarize_rejects_invalid_numbers(self):
        bad_runs = {
            "wall_s bool": make_run(wall_s=True),
            "wall_s string": make_run(wall_s="10"),
            "wall_s nan": make_run(wall_s=float("nan")),
            "wall_s inf": make_run(wall_s=float("inf")),
            "wall_s zero": make_run(wall_s=0),
            "wall_s negative": make_run(wall_s=-1),
            "wall_s above bound": make_run(wall_s=10 ** 12 + 1),
            "start_s bool": make_run(
                timeline=[{"start_s": True, "end_s": 5}]),
            "end_s string": make_run(
                timeline=[{"start_s": 0, "end_s": "5"}]),
            "end_s nan": make_run(
                timeline=[{"start_s": 0, "end_s": float("nan")}]),
            "start_s negative": make_run(
                timeline=[{"start_s": -1, "end_s": 5}]),
            "end_s above bound": make_run(
                wall_s=10 ** 12 + 1,
                timeline=[{"start_s": 0, "end_s": 5}]),
        }
        for label, bad in bad_runs.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    timing.summarize(bad)

    def test_summarize_does_not_mutate_input(self):
        run = make_run(wall_s=10.0,
                       timeline=[{"start_s": 0, "end_s": 4},
                                 {"start_s": 2, "end_s": 6}])
        snapshot = copy.deepcopy(run)
        timing.summarize(run)
        self.assertEqual(run, snapshot)


class SourcesTests(unittest.TestCase):
    def test_missing_usage_is_empty_list(self):
        self.assertEqual(quota.sources(make_run()), [])
        run = make_run()
        run["notes"] = "extra field ignored"
        self.assertEqual(quota.sources(run), [])

    def test_defaults_without_observed_and_samples(self):
        result = quota.sources(run_with_usage([make_source()]))
        self.assertEqual(result, [{
            "agent": "codex",
            "billing": "subscription",
            "attempts": 2,
            "metrics": {},
        }])

    def test_identical_sources_are_not_combined(self):
        entry = make_source(agent="codex", billing="subscription", attempts=2,
                            observed={"cost": 1.5}, samples={"cost": 2})
        result = quota.sources(run_with_usage(
            [copy.deepcopy(entry), copy.deepcopy(entry)]))
        expected = {
            "agent": "codex",
            "billing": "subscription",
            "attempts": 2,
            "metrics": {"cost": {"value": 1.5, "samples": 2,
                                 "complete": True}},
        }
        self.assertEqual(result, [expected, expected])

    def test_source_order_preserved(self):
        usage = [make_source(agent="kimi"),
                 make_source(agent="codex"),
                 make_source(agent="zzz")]
        result = quota.sources(run_with_usage(usage))
        self.assertEqual([entry["agent"] for entry in result],
                         ["kimi", "codex", "other"])

    def test_allowlist_normalization(self):
        usage = [
            make_source(agent="cursor", billing="metered"),
            make_source(agent="opencode2", billing="current"),
            make_source(agent="coordinator", billing="unknown"),
            make_source(agent="kimi", billing="local"),
            make_source(agent="some-random-agent", billing="prepaid"),
        ]
        result = quota.sources(run_with_usage(usage))
        self.assertEqual([entry["agent"] for entry in result],
                         ["cursor", "opencode2", "coordinator", "kimi",
                          "other"])
        self.assertEqual([entry["billing"] for entry in result],
                         ["metered", "current", "unknown", "local",
                          "other"])

    def test_metric_pairing_required(self):
        with self.assertRaises(ValueError):
            quota.sources(run_with_usage(
                [make_source(observed={"cost": 1.0})]))
        with self.assertRaises(ValueError):
            quota.sources(run_with_usage(
                [make_source(samples={"cost": 1})]))
        # extra unknown keys are ignored everywhere
        result = quota.sources(run_with_usage([
            make_source(observed={"cost": 1.0, "latency": 3},
                        samples={"cost": 1, "latency": 1})]))
        self.assertEqual(result[0]["metrics"], {
            "cost": {"value": 1.0, "samples": 1, "complete": False}})

    def test_complete_flag_and_measured_zero(self):
        usage = [make_source(
            attempts=3,
            observed={"cost": 0.0, "quota_used_pct": 40},
            samples={"cost": 3, "quota_used_pct": 1})]
        metrics = quota.sources(run_with_usage(usage))[0]["metrics"]
        # a measured zero is present, distinct from a missing metric
        self.assertEqual(metrics["cost"],
                         {"value": 0.0, "samples": 3, "complete": True})
        self.assertEqual(metrics["quota_used_pct"],
                         {"value": 40, "samples": 1, "complete": False})
        self.assertNotIn("input_tokens", metrics)

    def test_sources_reject_invalid_data(self):
        bad_usage = {
            "usage not list": "[]",
            "item not dict": [5],
            "agent missing": [{"billing": "local", "attempts": 1}],
            "agent empty": [make_source(agent="")],
            "agent not string": [make_source(agent=7)],
            "billing missing": [{"agent": "codex", "attempts": 1}],
            "billing empty": [make_source(billing="")],
            "attempts missing": [{"agent": "codex", "billing": "local"}],
            "attempts bool": [make_source(attempts=True)],
            "attempts zero": [make_source(attempts=0)],
            "attempts float": [make_source(attempts=2.0)],
            "attempts above bound": [make_source(attempts=10 ** 12 + 1)],
            "observed not dict": [make_source(observed=[1])],
            "samples not dict": [make_source(samples=3)],
            "cost string": [make_source(observed={"cost": "1"},
                                        samples={"cost": 1})],
            "cost bool": [make_source(observed={"cost": True},
                                      samples={"cost": 1})],
            "cost negative": [make_source(observed={"cost": -1.0},
                                          samples={"cost": 1})],
            "cost above bound": [make_source(observed={"cost": 10 ** 12 + 1},
                                             samples={"cost": 1})],
            "cost nan": [make_source(observed={"cost": float("nan")},
                                     samples={"cost": 1})],
            "token float": [make_source(observed={"input_tokens": 1.5},
                                        samples={"input_tokens": 1})],
            "samples zero": [make_source(observed={"cost": 1.0},
                                         samples={"cost": 0})],
            "samples above attempts": [
                make_source(attempts=2, observed={"cost": 1.0},
                            samples={"cost": 3})],
            "samples float": [make_source(observed={"cost": 1.0},
                                          samples={"cost": 1.5})],
            "samples bool": [make_source(observed={"cost": 1.0},
                                         samples={"cost": True})],
        }
        for label, usage in bad_usage.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    quota.sources(run_with_usage(usage))

    def test_sources_reject_invalid_run(self):
        for bad in ([], "run", 42):
            with self.subTest(repr(bad)):
                with self.assertRaises(ValueError):
                    quota.sources(bad)


class CompareTests(unittest.TestCase):
    def test_unaccepted_pairs_null_comparisons(self):
        pairs = [("defect", "accepted"), ("accepted", "aborted"),
                 ("defect", "defect")]
        for before_status, after_status in pairs:
            with self.subTest("%s/%s" % (before_status, after_status)):
                before = make_run(status=before_status)
                after = make_run(status=after_status)
                result = compare.compare(before, after)
                self.assertFalse(result["accepted"])
                self.assertIsNone(result["speedup"])
                self.assertIsNone(result["saved_s"])
                self.assertIsNone(result["saved_pct"])

    def test_accepted_pair_values(self):
        before = make_run(wall_s=100.0)
        after = make_run(wall_s=50.0)
        result = compare.compare(before, after)
        self.assertTrue(result["accepted"])
        self.assertEqual(result["speedup"], 2.0)
        self.assertEqual(result["saved_s"], 50.0)
        self.assertEqual(result["saved_pct"], 50.0)

        # accepted rework is still comparable; first_pass is kept
        before = make_run(wall_s=7.0, first_pass=False)
        after = make_run(wall_s=3.0)
        result = compare.compare(before, after)
        self.assertTrue(result["accepted"])
        self.assertFalse(result["before"]["first_pass"])
        self.assertEqual(result["speedup"], round(7.0 / 3.0, 3))
        self.assertEqual(result["speedup"], 2.333)
        self.assertEqual(result["saved_s"], 4.0)
        self.assertEqual(result["saved_pct"], round(100.0 * 4.0 / 7.0, 3))
        self.assertEqual(result["saved_pct"], 57.143)

    def test_slowdown_stays_negative(self):
        before = make_run(wall_s=10.0)
        after = make_run(wall_s=20.0)
        result = compare.compare(before, after)
        self.assertTrue(result["accepted"])
        self.assertEqual(result["speedup"], 0.5)
        self.assertEqual(result["saved_s"], -10.0)
        self.assertEqual(result["saved_pct"], -100.0)

    def test_structure_keys_and_sources(self):
        before = run_with_usage([make_source()])
        after = make_run()
        result = compare.compare(before, after)
        self.assertEqual(set(result), TOP_KEYS)
        for side in ("before", "after"):
            self.assertEqual(set(result[side]), TIMING_KEYS | {"sources"})
            self.assertIsInstance(result[side]["sources"], list)
        self.assertEqual(len(result["before"]["sources"]), 1)
        self.assertEqual(result["after"]["sources"], [])

    def test_inputs_not_mutated(self):
        before = make_run(wall_s=9.0,
                          timeline=[{"start_s": 0, "end_s": 4}])
        before["usage"] = [make_source(observed={"cost": 2.5},
                                       samples={"cost": 2})]
        after = make_run(wall_s=3.0)
        snapshot_before = copy.deepcopy(before)
        snapshot_after = copy.deepcopy(after)
        compare.compare(before, after)
        timing.summarize(before)
        quota.sources(before)
        self.assertEqual(before, snapshot_before)
        self.assertEqual(after, snapshot_after)

    def test_compare_rejects_invalid_runs(self):
        for bad in ({}, 42, [], "run"):
            with self.subTest(repr(bad)):
                with self.assertRaises(ValueError):
                    compare.compare(bad, make_run())
                with self.assertRaises(ValueError):
                    compare.compare(make_run(), bad)


class CliTests(unittest.TestCase):
    def setUp(self):
        handler = tempfile.TemporaryDirectory(prefix="ao-compare-cli-")
        self.tmp = handler.name
        self.addCleanup(handler.cleanup)

    def test_cli_success_json(self):
        before = make_run(wall_s=100.0,
                          timeline=[{"start_s": 0, "end_s": 100}])
        after = make_run(wall_s=50.0, timeline=[{"start_s": 0, "end_s": 50}])
        before_path = write_json(self.tmp, "before.json", before)
        after_path = write_json(self.tmp, "after.json", after)
        snapshot = set(os.listdir(self.tmp))
        # the tool must work in any directory
        proc = cli([before_path, after_path], cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertEqual(set(payload), TOP_KEYS)
        self.assertEqual(payload, compare.compare(before, after))
        # no file writes
        self.assertEqual(set(os.listdir(self.tmp)), snapshot)

    def test_cli_markdown_required_strings(self):
        ok = make_run(wall_s=10.0)
        bad = make_run(wall_s=20.0, status="defect", first_pass=False)
        ok_path = write_json(self.tmp, "ok.json", ok)
        bad_path = write_json(self.tmp, "bad.json", bad)
        # unaccepted pair: explicit marker instead of numbers
        proc = cli([ok_path, bad_path, "--markdown"], cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("# Сравнение запусков", proc.stdout)
        self.assertIn("Нет сравнения", proc.stdout)
        # accepted pair: no marker
        proc = cli([ok_path, ok_path, "--markdown"], cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("# Сравнение запусков", proc.stdout)
        self.assertNotIn("Нет сравнения", proc.stdout)

    def test_cli_markdown_privacy_and_missing_usage(self):
        secret_agent = "secret-agent-9f31"
        secret_billing = "secret-billing-77"
        before = make_run(wall_s=10.0)  # no usage at all
        after = make_run(wall_s=10.0)
        after["usage"] = [make_source(agent=secret_agent,
                                      billing=secret_billing, attempts=2,
                                      observed={"cost": 1.25},
                                      samples={"cost": 1})]
        before_path = write_json(self.tmp, "before.json", before)
        after_path = write_json(self.tmp, "after.json", after)
        proc = cli([before_path, after_path, "--markdown"], cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # only allowlisted content: raw identifiers replaced by "other"
        self.assertNotIn(secret_agent, proc.stdout)
        self.assertNotIn(secret_billing, proc.stdout)
        self.assertIn("other", proc.stdout)
        self.assertIn("cost", proc.stdout)
        # missing usage is not rendered as measured zero
        self.assertNotIn("input_tokens", proc.stdout)
        self.assertNotIn(self.tmp, proc.stdout)

    def test_cli_failures_exit_2(self):
        good = make_run(wall_s=10.0)
        good_path = write_json(self.tmp, "good.json", good)
        bad_path = write_json(self.tmp, "bad.json", {"wall_s": -3})
        nondict_path = write_json(self.tmp, "nondict.json", "just a string")
        malformed_path = os.path.join(self.tmp, "malformed.json")
        with open(malformed_path, "w", encoding="utf-8") as handle:
            handle.write('{"wall_s": SensitiveValue-424242')
        missing_path = os.path.join(self.tmp, "does-not-exist.json")
        cases = {
            "no args": [],
            "one arg": [good_path],
            "three files": [good_path, good_path, good_path],
            "flag only": ["--markdown"],
            "unknown flag": ["--verbose", good_path, good_path],
            "missing file": [missing_path, good_path],
            "malformed json": [malformed_path, good_path],
            "invalid data": [bad_path, good_path],
            "non-dict json": [nondict_path, good_path],
        }
        for label, args in cases.items():
            with self.subTest(label):
                proc = cli(args, cwd=self.tmp)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(proc.stdout, "")
                self.assertNotEqual(proc.stderr.strip(), "")
                self.assertNotIn("Traceback", proc.stderr)
                self.assertNotIn(missing_path, proc.stderr)
                self.assertNotIn(good_path, proc.stderr)
                self.assertNotIn("SensitiveValue-424242", proc.stderr)


if __name__ == "__main__":
    unittest.main()