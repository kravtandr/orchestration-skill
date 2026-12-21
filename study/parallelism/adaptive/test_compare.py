"""Contract tests for the offline run-comparison bundle.

Covers compare.py together with its siblings timing.py and quota.py via the
public interface only: function results, validation errors, and the CLI
contract (success JSON/Markdown, failure exit code 2 with a generic message).

Run from the bundle directory:  python3 -B -m unittest test_compare
"""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
COMPARE_PY = os.path.join(HERE, "compare.py")

import compare  # noqa: E402  (bare sibling import, no package)
import quota  # noqa: E402
import timing  # noqa: E402

SUMMARY_KEYS = {
    "wall_s", "status", "first_pass", "attempts", "work_s", "busy_s",
    "parallel_s", "peak", "tail_s",
}
COMPARE_KEYS = {"before", "after", "accepted", "speedup", "saved_s", "saved_pct"}


def make_run(wall_s=10.0, status="accepted", first_pass=True, timeline=None,
             usage=None, **extra):
    run = {
        "wall_s": wall_s,
        "status": status,
        "first_pass": first_pass,
        "timeline": list(timeline) if timeline is not None else [],
    }
    if usage is not None:
        run["usage"] = usage
    run.update(extra)
    return run


def span(start, end):
    return {"start_s": start, "end_s": end}


def run_cli(*args, expect=None):
    """Invoke compare.py as a subprocess; return the CompletedProcess."""
    proc = subprocess.run(
        [sys.executable, "-B", COMPARE_PY] + list(args),
        capture_output=True, text=True,
        cwd=tempfile.gettempdir(),
    )
    if expect is not None:
        assert proc.returncode == expect, (
            "expected exit %s, got %s\nstdout=%r\nstderr=%r"
            % (expect, proc.returncode, proc.stdout, proc.stderr))
    return proc


class TimingTests(unittest.TestCase):
    def test_touching_intervals_do_not_overlap(self):
        # Touching endpoints (0-5, 5-8) must not count as overlap, and the
        # gap (8-9) must not count as busy time.
        run = make_run(wall_s=10.0, timeline=[span(0, 5), span(5, 8),
                                              span(9, 10)])
        out = timing.summarize(run)
        self.assertEqual(out["attempts"], 3)
        self.assertEqual(out["work_s"], 9.0)
        self.assertEqual(out["busy_s"], 9.0)
        self.assertEqual(out["parallel_s"], 0.0)
        self.assertEqual(out["peak"], 1)
        self.assertEqual(out["tail_s"], 0.0)

    def test_triple_overlap_counted_once(self):
        run = make_run(wall_s=14.0,
                       timeline=[span(0, 10), span(2, 12), span(4, 14)])
        out = timing.summarize(run)
        self.assertEqual(out["attempts"], 3)
        self.assertEqual(out["work_s"], 30.0)
        self.assertEqual(out["busy_s"], 14.0)
        # 2+ active from t=2 to t=12 -> 10; the triple zone counts once.
        self.assertEqual(out["parallel_s"], 10.0)
        self.assertEqual(out["peak"], 3)
        self.assertEqual(out["tail_s"], 0.0)

    def test_empty_timeline_and_zero_duration_attempt(self):
        empty = timing.summarize(make_run(wall_s=10.0, timeline=[]))
        self.assertEqual(empty["attempts"], 0)
        self.assertEqual(empty["work_s"], 0.0)
        self.assertEqual(empty["busy_s"], 0.0)
        self.assertEqual(empty["parallel_s"], 0.0)
        self.assertEqual(empty["peak"], 0)
        self.assertEqual(empty["tail_s"], 10.0)

        zero = timing.summarize(make_run(wall_s=10.0, timeline=[span(5, 5)]))
        self.assertEqual(zero["attempts"], 1)
        self.assertEqual(zero["work_s"], 0.0)
        self.assertEqual(zero["peak"], 0)
        self.assertEqual(zero["tail_s"], 5.0)

    def test_invalid_numeric_types_and_bounds_raise(self):
        bad = [
            make_run(wall_s=True),
            make_run(wall_s="10"),
            make_run(wall_s=None),
            make_run(wall_s=-1.0),
            make_run(wall_s=0),
            make_run(wall_s=float("nan")),
            make_run(wall_s=float("inf")),
            make_run(wall_s=10 ** 12 + 1),
            make_run(timeline=[span(-1, 5)]),
            make_run(timeline=[span(3, 2)]),
            make_run(timeline=[span(0, 10.01)]),
            make_run(timeline=[span(True, 5)]),
            make_run(timeline=[{"start_s": 0}]),
            make_run(timeline="not-a-list"),
            make_run(status="done"),
            make_run(first_pass="yes"),
        ]
        for run in bad:
            with self.assertRaises(ValueError, msg=repr(run)):
                timing.summarize(run)

    def test_upper_bound_is_included_and_order_is_irrelevant(self):
        big = timing.summarize(make_run(wall_s=10 ** 12,
                                        timeline=[span(0, 10 ** 12)]))
        self.assertEqual(big["peak"], 1)
        base = [span(0, 4), span(2, 6), span(5, 9)]
        first = timing.summarize(make_run(wall_s=10.0, timeline=list(base)))
        second = timing.summarize(
            make_run(wall_s=10.0, timeline=list(reversed(base))))
        self.assertEqual(first, second)

    def test_computed_times_rounded_to_three_decimals(self):
        run = make_run(wall_s=10.0, timeline=[span(0.33333, 1.66667)])
        out = timing.summarize(run)
        self.assertEqual(out["work_s"], round(1.33334, 3))
        self.assertEqual(out["busy_s"], round(1.33334, 3))
        self.assertEqual(out["tail_s"], round(10.0 - 1.66667, 3))


class QuotaTests(unittest.TestCase):
    def test_missing_usage_means_empty_list(self):
        self.assertEqual(quota.sources({}), [])
        self.assertEqual(quota.sources(make_run()), [])

    def test_multiple_identical_sources_are_not_combined(self):
        entry = {"agent": "codex", "billing": "metered", "attempts": 2,
                 "usage": {"observed": {"quota_used_pct": 60.0},
                           "samples": {"quota_used_pct": 1}}}
        # Rebuild without the nested "usage" key naming clash: metric data
        # lives under observed/samples per the interface.
        entry = {"agent": "codex", "billing": "metered", "attempts": 2,
                 "observed": {"quota_used_pct": 60.0},
                 "samples": {"quota_used_pct": 1}}
        run = make_run(usage=[copy.deepcopy(entry), copy.deepcopy(entry)])
        out = quota.sources(run)
        self.assertEqual(len(out), 2)
        for item in out:
            self.assertEqual(set(item.keys()), {"agent", "billing",
                                                "attempts", "metrics"})
            self.assertEqual(item["agent"], "codex")
            self.assertEqual(item["billing"], "metered")
            self.assertEqual(item["metrics"]["quota_used_pct"]["value"], 60.0)
            self.assertFalse(item["metrics"]["quota_used_pct"]["complete"])

    def test_unknown_agent_and_billing_become_other(self):
        run = make_run(usage=[
            {"agent": "gemini", "billing": "enterprise", "attempts": 1},
            {"agent": "cursor", "billing": "subscription", "attempts": 1},
        ])
        out = quota.sources(run)
        self.assertEqual(out[0]["agent"], "other")
        self.assertEqual(out[0]["billing"], "other")
        self.assertEqual(out[1]["agent"], "cursor")
        self.assertEqual(out[1]["billing"], "subscription")

    def test_metric_pairing_and_sample_bounds_raise(self):
        base = {"agent": "codex", "billing": "local", "attempts": 3}
        bad = [
            dict(base, observed={"cost": 1.0}),
            dict(base, samples={"cost": 1}),
            dict(base, observed={"cost": 1.0}, samples={"cost": 0}),
            dict(base, observed={"cost": 1.0}, samples={"cost": 4}),
            dict(base, observed={"cost": 1.0}, samples={"cost": 1.5}),
            dict(base, observed={"cost": True}, samples={"cost": 1}),
            dict(base, observed={"input_tokens": 1.5}, samples={"input_tokens": 1}),
            dict(base, observed={"cost": "1.0"}, samples={"cost": 1}),
            dict(base, observed={"cost": float("inf")}, samples={"cost": 1}),
            dict(base, attempts=0),
            dict(base, attempts=True),
            dict(base, attempts=1.0),
            dict(base, attempts=10 ** 12 + 1),
            dict(base, agent=""),
            dict(base, billing=""),
        ]
        for entry in bad:
            with self.assertRaises(ValueError, msg=repr(entry)):
                quota.sources(make_run(usage=[entry]))

    def test_partial_metrics_and_complete_flag(self):
        run = make_run(usage=[{
            "agent": "opencode2", "billing": "current", "attempts": 2,
            "observed": {"input_tokens": 10, "cost": 0.5},
            "samples": {"input_tokens": 2, "cost": 1},
        }])
        out = quota.sources(run)
        metrics = out[0]["metrics"]
        self.assertEqual(set(metrics.keys()), {"input_tokens", "cost"})
        self.assertEqual(metrics["input_tokens"],
                         {"value": 10, "samples": 2, "complete": True})
        self.assertEqual(metrics["cost"],
                         {"value": 0.5, "samples": 1, "complete": False})
        # Measured zero stays present and is distinct from a missing metric.
        run2 = make_run(usage=[{
            "agent": "kimi", "billing": "unknown", "attempts": 1,
            "observed": {"cache_tokens": 0}, "samples": {"cache_tokens": 1},
        }])
        out2 = quota.sources(run2)
        self.assertEqual(out2[0]["metrics"]["cache_tokens"]["value"], 0)
        self.assertTrue(out2[0]["metrics"]["cache_tokens"]["complete"])

    def test_usage_structure_and_extra_fields(self):
        with self.assertRaises(ValueError):
            quota.sources(make_run(usage={"observed": {}}))
        with self.assertRaises(ValueError):
            quota.sources(make_run(usage=[{"agent": "codex"}]))
        # Extra fields are ignored everywhere.
        run = make_run(usage=[{
            "agent": "codex", "billing": "metered", "attempts": 1,
            "raw_prompt": "SECRET-QUOTA", "extra": 123,
        }])
        out = quota.sources(run)
        self.assertEqual(set(out[0].keys()),
                         {"agent", "billing", "attempts", "metrics"})
        self.assertEqual(out[0]["metrics"], {})


class CompareTests(unittest.TestCase):
    def test_shape_and_values_for_accepted_pair(self):
        before = make_run(wall_s=7.0, timeline=[span(0, 7)])
        after = make_run(wall_s=3.0, timeline=[span(0, 3)])
        out = compare.compare(before, after)
        self.assertEqual(set(out.keys()), COMPARE_KEYS)
        self.assertTrue(out["accepted"])
        for side in ("before", "after"):
            self.assertEqual(set(out[side].keys()), SUMMARY_KEYS | {"sources"})
        self.assertEqual(out["speedup"], round(7.0 / 3.0, 3))
        self.assertEqual(out["saved_s"], round(4.0, 3))
        self.assertEqual(out["saved_pct"], round(100.0 * 4.0 / 7.0, 3))
        self.assertEqual(out["before"]["sources"], [])
        self.assertEqual(out["after"]["sources"], [])

    def test_unaccepted_pairs_have_no_computed_comparison(self):
        for status_before, status_after in [("aborted", "accepted"),
                                            ("accepted", "defect"),
                                            ("aborted", "defect")]:
            out = compare.compare(make_run(status=status_before),
                                  make_run(status=status_after))
            self.assertFalse(out["accepted"])
            self.assertIsNone(out["speedup"])
            self.assertIsNone(out["saved_s"])
            self.assertIsNone(out["saved_pct"])
            self.assertEqual(set(out.keys()), COMPARE_KEYS)

    def test_slowdown_keeps_negative_savings(self):
        out = compare.compare(make_run(wall_s=4.0), make_run(wall_s=6.0))
        self.assertTrue(out["accepted"])
        self.assertLess(out["saved_s"], 0)
        self.assertLess(out["saved_pct"], 0)
        self.assertEqual(out["saved_s"], round(-2.0, 3))
        self.assertEqual(out["saved_pct"], round(-50.0, 3))
        self.assertEqual(out["speedup"], round(4.0 / 6.0, 3))

    def test_rework_is_comparable_and_first_pass_kept(self):
        before = make_run(wall_s=5.0, first_pass=False, status="accepted")
        after = make_run(wall_s=5.0, first_pass=True, status="accepted")
        out = compare.compare(before, after)
        self.assertTrue(out["accepted"])
        self.assertFalse(out["before"]["first_pass"])
        self.assertTrue(out["after"]["first_pass"])
        self.assertEqual(out["speedup"], 1.0)
        self.assertEqual(out["saved_s"], 0.0)
        self.assertEqual(out["saved_pct"], 0.0)

    def test_inputs_not_mutated_and_extra_fields_ignored(self):
        before = make_run(wall_s=8.0, timeline=[span(0, 8)],
                          note="SENTINEL-BEFORE",
                          usage=[{"agent": "codex", "billing": "local",
                                  "attempts": 1, "raw": "SENTINEL-RAW"}])
        after = make_run(wall_s=4.0, timeline=[span(0, 4)])
        snapshot = copy.deepcopy({"before": before, "after": after})
        out = compare.compare(before, after)
        self.assertEqual({"before": before, "after": after}, snapshot)
        again = compare.compare(before, after)
        self.assertEqual(out, again)
        self.assertNotIn("note", json.dumps(out))
        self.assertNotIn("SENTINEL-BEFORE", json.dumps(out))
        self.assertNotIn("SENTINEL-RAW", json.dumps(out))

    def test_invalid_runs_raise_value_error(self):
        with self.assertRaises(ValueError):
            compare.compare(make_run(status="done"), make_run())
        with self.assertRaises(ValueError):
            compare.compare(make_run(), make_run(wall_s=True))
        with self.assertRaises(ValueError):
            compare.compare(make_run(), "not-a-dict")


class CliTests(unittest.TestCase):
    def _write(self, tmp, name, payload):
        path = os.path.join(tmp, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        return path

    def test_cli_success_json_matches_function(self):
        before = make_run(wall_s=7.0, timeline=[span(0, 7)],
                          usage=[{"agent": "codex", "billing": "metered",
                                  "attempts": 1,
                                  "observed": {"cost": 0.25},
                                  "samples": {"cost": 1}},
                                 {"agent": "codex", "billing": "metered",
                                  "attempts": 1,
                                  "observed": {"cost": 0.25},
                                  "samples": {"cost": 1}},
                                 {"agent": "nope", "billing": "nope",
                                  "attempts": 1}])
        after = make_run(wall_s=3.5, timeline=[span(0, 3.5)])
        with tempfile.TemporaryDirectory() as tmp:
            b = self._write(tmp, "before.json", before)
            a = self._write(tmp, "after.json", after)
            proc = run_cli(b, a, expect=0)
            self.assertEqual(proc.stderr, "")
            payload = json.loads(proc.stdout)
            self.assertEqual(set(payload.keys()), COMPARE_KEYS)
            self.assertEqual(payload, compare.compare(before, after))
            self.assertTrue(payload["accepted"])

    def test_cli_markdown_has_required_strings_and_privacy(self):
        before = make_run(wall_s=7.0, timeline=[span(0, 7)],
                          note="SENTINEL-NOTE",
                          usage=[{"agent": "codex", "billing": "local",
                                  "attempts": 2, "raw": "SENTINEL-RAW",
                                  "observed": {"input_tokens": 5},
                                  "samples": {"input_tokens": 2}}])
        after = make_run(wall_s=3.5, timeline=[span(0, 3.5)],
                         status="aborted")
        with tempfile.TemporaryDirectory() as tmp:
            b = self._write(tmp, "before.json", before)
            a = self._write(tmp, "after.json", after)
            proc = run_cli(b, a, "--markdown", expect=0)
            self.assertEqual(proc.stderr, "")
            text = proc.stdout
            self.assertIn("# Сравнение запусков", text)
            self.assertIn("Нет сравнения", text)
            self.assertNotIn("SENTINEL-NOTE", text)
            self.assertNotIn("SENTINEL-RAW", text)
            self.assertNotIn(tmp, text)
            self.assertNotIn(b, text)

    def test_cli_failures_exit_2_without_leaks(self):
        valid = make_run(wall_s=5.0)
        with tempfile.TemporaryDirectory() as tmp:
            good = self._write(tmp, "good.json", valid)
            bad_json = os.path.join(tmp, "bad.json")
            with open(bad_json, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            bad_data = self._write(tmp, "baddata.json",
                                   make_run(wall_s=True))
            missing = os.path.join(tmp, "does-not-exist.json")
            cases = [
                (missing, good),
                (good, missing),
                (bad_json, good),
                (good, bad_json),
                (bad_data, good),
                (good, bad_data),
            ]
            for first, second in cases:
                proc = run_cli(first, second, expect=2)
                self.assertEqual(proc.stdout, "")
                self.assertNotEqual(proc.stderr, "")
                self.assertNotIn("Traceback", proc.stderr)
                self.assertNotIn(tmp, proc.stderr)
                self.assertNotIn(first, proc.stderr)
                self.assertNotIn(second, proc.stderr)

    def test_cli_bad_invocation_exits_2(self):
        for args in ([], ["only-one.json"]):
            proc = run_cli(*args, expect=2)
            self.assertEqual(proc.stdout, "")
            self.assertNotEqual(proc.stderr, "")
            self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()