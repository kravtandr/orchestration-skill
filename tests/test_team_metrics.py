"""Independent tests for adaptive-orchestrator/scripts/team_metrics.py.

Overlap metrics are cross-checked against a separate coordinate-compression
implementation (brute_force below) on crafted and randomized inputs, so the
sweep line is not validated against itself.
"""
import copy
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import team_metrics


EXPECTED_KEYS = {
    "wall_s", "worker_s", "parallel_s", "idle_s", "peak",
    "launch_s", "launch_n", "integration_s", "verify_s", "tail_s",
    "attempts", "accepted", "reworked", "by_agent",
}


def make_attempt(attempt_id, agent, started, ended, outcome="accepted", **extra):
    record = {
        "id": attempt_id,
        "agent": agent,
        "started": started,
        "ended": ended,
        "outcome": outcome,
    }
    record.update(extra)
    return record


def brute_force(intervals):
    """Independent (non-sweep) computation: coordinate compression.

    Splits time at every endpoint and counts active intervals at each
    segment midpoint.  Returns ``(parallel_s, peak, union_s)`` under the
    same half-open convention as the module.
    """
    points = sorted({t for interval in intervals for t in interval})
    parallel = 0.0
    peak = 0
    union = 0.0
    for lo, hi in zip(points, points[1:]):
        mid = (lo + hi) / 2.0
        active = sum(1 for s, e in intervals if s < mid < e)
        if active >= 2:
            parallel += hi - lo
        if active >= 1:
            union += hi - lo
        peak = max(peak, active)
    return parallel, peak, union


class BasicsTest(unittest.TestCase):
    def test_empty_attempts_valid(self):
        result = team_metrics.summarize([], 100.0, 160.0)
        self.assertEqual(set(result), EXPECTED_KEYS)
        self.assertEqual(result["wall_s"], 60.0)
        self.assertEqual(result["worker_s"], 0.0)
        self.assertEqual(result["parallel_s"], 0.0)
        self.assertEqual(result["idle_s"], 60.0)
        self.assertEqual(result["peak"], 0)
        self.assertIsNone(result["launch_s"])
        self.assertEqual(result["launch_n"], 0)
        self.assertEqual(result["integration_s"], 0.0)
        self.assertEqual(result["verify_s"], 0.0)
        self.assertIsNone(result["tail_s"])
        self.assertEqual(result["attempts"], 0)
        self.assertEqual(result["accepted"], 0)
        self.assertEqual(result["reworked"], 0)
        self.assertEqual(result["by_agent"], {})

    def test_zero_length_run(self):
        result = team_metrics.summarize([], 42.0, 42.0)
        self.assertEqual(result["wall_s"], 0.0)
        self.assertEqual(result["idle_s"], 0.0)

    def test_single_worker_run(self):
        attempts = [make_attempt("a1", "codex", 5.0, 15.0, "accepted")]
        result = team_metrics.summarize(attempts, 0.0, 20.0)
        self.assertEqual(result["wall_s"], 20.0)
        self.assertEqual(result["worker_s"], 10.0)
        self.assertEqual(result["parallel_s"], 0.0)
        self.assertEqual(result["idle_s"], 10.0)
        self.assertEqual(result["peak"], 1)
        self.assertEqual(result["tail_s"], 5.0)
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(result["reworked"], 0)
        self.assertEqual(result["by_agent"], {"codex": {"attempts": 1, "seconds": 10.0}})
        self.assertIsNone(result["launch_s"])
        self.assertEqual(result["launch_n"], 0)

    def test_int_timestamps_and_output_types(self):
        result = team_metrics.summarize(
            [make_attempt("a", "codex", 0, 10)], 0, 20)
        for key in ("wall_s", "worker_s", "parallel_s", "idle_s",
                    "integration_s", "verify_s", "tail_s"):
            self.assertIsInstance(result[key], float)
        self.assertIsInstance(result["peak"], int)
        self.assertIsInstance(result["attempts"], int)
        self.assertIsInstance(result["launch_n"], int)
        for entry in result["by_agent"].values():
            self.assertIsInstance(entry["attempts"], int)
            self.assertIsInstance(entry["seconds"], float)

    def test_tuple_of_attempts_accepted(self):
        attempts = (make_attempt("a", "codex", 0.0, 5.0),)
        result = team_metrics.summarize(attempts, 0.0, 5.0)
        self.assertEqual(result["attempts"], 1)


class OverlapTest(unittest.TestCase):
    def test_three_way_overlap_sweep(self):
        # Run [0, 20); attempts a [0,10), b [5,15), c [8,12).
        # Active counts: [0,5)=1, [5,8)=2, [8,10)=3, [10,12)=2, [12,15)=1.
        intervals = [(0.0, 10.0), (5.0, 15.0), (8.0, 12.0)]
        attempts = [
            make_attempt("a", "codex", 0.0, 10.0),
            make_attempt("b", "opencode2", 5.0, 15.0),
            make_attempt("c", "claude", 8.0, 12.0),
        ]
        result = team_metrics.summarize(attempts, 0.0, 20.0)
        self.assertEqual(result["parallel_s"], 7.0)
        self.assertEqual(result["peak"], 3)
        self.assertEqual(result["idle_s"], 5.0)
        self.assertEqual(result["worker_s"], 24.0)
        self.assertEqual(result["tail_s"], 5.0)
        # cross-check against the independent coordinate-compression method
        parallel, peak, union = brute_force(intervals)
        self.assertEqual(result["parallel_s"], round(parallel, 3))
        self.assertEqual(result["peak"], peak)
        self.assertEqual(result["idle_s"], round(20.0 - union, 3))

    def test_touching_intervals_are_not_parallel(self):
        attempts = [
            make_attempt("a", "codex", 0.0, 5.0),
            make_attempt("b", "claude", 5.0, 10.0),
            make_attempt("c", "opencode2", 10.0, 15.0),
        ]
        result = team_metrics.summarize(attempts, 0.0, 15.0)
        self.assertEqual(result["parallel_s"], 0.0)
        self.assertEqual(result["peak"], 1)
        self.assertEqual(result["idle_s"], 0.0)

    def test_zero_duration_attempt_inside_another(self):
        attempts = [
            make_attempt("a", "codex", 0.0, 10.0),
            make_attempt("b", "claude", 3.0, 3.0),
        ]
        result = team_metrics.summarize(attempts, 0.0, 10.0)
        self.assertEqual(result["peak"], 1)
        self.assertEqual(result["parallel_s"], 0.0)
        self.assertEqual(result["worker_s"], 10.0)
        self.assertEqual(result["attempts"], 2)

    def test_nested_intervals(self):
        intervals = [(0.0, 100.0), (10.0, 20.0), (30.0, 40.0)]
        attempts = [
            make_attempt("outer", "codex", 0.0, 100.0),
            make_attempt("inner1", "claude", 10.0, 20.0),
            make_attempt("inner2", "opencode2", 30.0, 40.0),
        ]
        result = team_metrics.summarize(attempts, 0.0, 100.0)
        parallel, peak, union = brute_force(intervals)
        self.assertEqual(result["parallel_s"], round(parallel, 3))  # 20.0
        self.assertEqual(result["peak"], peak)  # 2
        self.assertEqual(result["idle_s"], round(100.0 - union, 3))  # 80.0


class CoordinatorTest(unittest.TestCase):
    def test_coordinator_counts_for_parallel_not_worker_time(self):
        attempts = [
            make_attempt("coord", "coordinator", 0.0, 20.0),
            make_attempt("w", "codex", 5.0, 10.0),
        ]
        result = team_metrics.summarize(attempts, 0.0, 20.0)
        self.assertEqual(result["worker_s"], 5.0)
        self.assertEqual(result["peak"], 2)
        self.assertEqual(result["parallel_s"], 5.0)
        self.assertEqual(result["idle_s"], 0.0)
        self.assertEqual(result["tail_s"], 10.0)
        self.assertEqual(result["by_agent"], {
            "coordinator": {"attempts": 1, "seconds": 20.0},
            "codex": {"attempts": 1, "seconds": 5.0},
        })

    def test_only_coordinator_attempts(self):
        attempts = [make_attempt("c1", "coordinator", 0.0, 10.0)]
        result = team_metrics.summarize(attempts, 0.0, 10.0)
        self.assertEqual(result["worker_s"], 0.0)
        self.assertIsNone(result["tail_s"])
        self.assertEqual(result["peak"], 1)
        self.assertEqual(result["idle_s"], 0.0)
        self.assertEqual(result["attempts"], 1)

    def test_coordinator_name_prefix_is_a_worker(self):
        # Only the exact name "coordinator" is excluded.
        attempts = [make_attempt("c2", "coordinator2", 0.0, 4.0)]
        result = team_metrics.summarize(attempts, 0.0, 4.0)
        self.assertEqual(result["worker_s"], 4.0)
        self.assertEqual(result["tail_s"], 0.0)


class LaunchTest(unittest.TestCase):
    def test_launch_sums_known_ready_samples(self):
        attempts = [
            make_attempt("a", "codex", 0.0, 10.0, ready=2.0),
            make_attempt("b", "codex", 5.0, 15.0, ready=7.5),
            make_attempt("c", "claude", 20.0, 25.0),               # no ready key
            make_attempt("d", "claude", 30.0, 35.0, ready=None),   # explicit None
        ]
        result = team_metrics.summarize(attempts, 0.0, 40.0)
        self.assertEqual(result["launch_s"], 4.5)  # 2.0 + 2.5
        self.assertEqual(result["launch_n"], 2)

    def test_launch_none_without_samples(self):
        attempts = [
            make_attempt("a", "codex", 0.0, 10.0),
            make_attempt("b", "codex", 10.0, 20.0, ready=None),
        ]
        result = team_metrics.summarize(attempts, 0.0, 20.0)
        self.assertIsNone(result["launch_s"])
        self.assertEqual(result["launch_n"], 0)

    def test_ready_equals_started_or_ended_is_valid(self):
        attempts = [
            make_attempt("a", "codex", 0.0, 10.0, ready=0.0),
            make_attempt("b", "claude", 10.0, 20.0, ready=20.0),
        ]
        result = team_metrics.summarize(attempts, 0.0, 20.0)
        self.assertEqual(result["launch_s"], 10.0)  # 0.0 + (20.0 - 10.0)
        self.assertEqual(result["launch_n"], 2)


class KindTest(unittest.TestCase):
    def test_kind_defaults_to_work(self):
        attempts = [make_attempt("a", "codex", 0.0, 10.0)]  # no kind key
        result = team_metrics.summarize(attempts, 0.0, 10.0)
        self.assertEqual(result["integration_s"], 0.0)
        self.assertEqual(result["verify_s"], 0.0)
        self.assertEqual(result["worker_s"], 10.0)

    def test_integration_and_verification_unions(self):
        attempts = [
            make_attempt("i1", "codex", 0.0, 5.0, kind="integration"),
            make_attempt("i2", "claude", 3.0, 8.0, kind="integration"),
            make_attempt("v1", "codex", 2.0, 4.0, kind="verification"),
            make_attempt("v2", "claude", 6.0, 7.0, kind="verification"),
            make_attempt("w1", "opencode2", 10.0, 12.0),  # default work
        ]
        result = team_metrics.summarize(attempts, 0.0, 12.0)
        self.assertEqual(result["integration_s"], 8.0)   # union [0,8)
        self.assertEqual(result["verify_s"], 3.0)        # [2,4) + [6,7)
        self.assertEqual(result["worker_s"], 15.0)       # 5+5+2+1+2

    def test_review_and_research_kinds_accepted(self):
        attempts = [
            make_attempt("r1", "codex", 0.0, 4.0, kind="review"),
            make_attempt("r2", "claude", 5.0, 9.0, kind="research"),
        ]
        result = team_metrics.summarize(attempts, 0.0, 10.0)
        self.assertEqual(result["worker_s"], 8.0)
        self.assertEqual(result["integration_s"], 0.0)
        self.assertEqual(result["verify_s"], 0.0)


class OutcomeAndAgentTest(unittest.TestCase):
    def test_counts_and_by_agent(self):
        attempts = [
            make_attempt("a1", "codex", 0.0, 6.0, "accepted"),
            make_attempt("a2", "codex", 6.0, 12.0, "reworked"),
            make_attempt("a3", "codex", 12.0, 18.0, "rejected"),
            make_attempt("b1", "claude", 0.0, 4.0, "failed"),
            make_attempt("b2", "claude", 4.0, 8.0, "cancelled"),
            make_attempt("b3", "claude", 8.0, 9.0, "custom-outcome"),
            make_attempt("c1", "coordinator", 0.0, 30.0, "accepted"),
        ]
        result = team_metrics.summarize(attempts, 0.0, 30.0)
        self.assertEqual(result["attempts"], 7)
        self.assertEqual(result["accepted"], 2)
        self.assertEqual(result["reworked"], 1)
        self.assertEqual(result["by_agent"], {
            "codex": {"attempts": 3, "seconds": 18.0},
            "claude": {"attempts": 3, "seconds": 9.0},
            "coordinator": {"attempts": 1, "seconds": 30.0},
        })

    def test_outcome_matching_is_case_sensitive(self):
        attempts = [
            make_attempt("a", "codex", 0.0, 5.0, "Accepted"),
            make_attempt("b", "codex", 5.0, 9.0, "REWORKED"),
        ]
        result = team_metrics.summarize(attempts, 0.0, 10.0)
        self.assertEqual(result["accepted"], 0)
        self.assertEqual(result["reworked"], 0)
        self.assertEqual(result["attempts"], 2)

    def test_retries_are_separate_rows(self):
        attempts = [
            make_attempt("run1-try1", "codex", 0.0, 5.0, "failed"),
            make_attempt("run1-try2", "codex", 5.0, 12.0, "accepted"),
        ]
        result = team_metrics.summarize(attempts, 0.0, 12.0)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["by_agent"]["codex"]["attempts"], 2)
        self.assertEqual(result["by_agent"]["codex"]["seconds"], 12.0)
        self.assertEqual(result["accepted"], 1)


class NoMutationTest(unittest.TestCase):
    def test_inputs_not_mutated(self):
        attempts = [
            make_attempt("a", "codex", 0.0, 10.0, ready=1.0, kind="integration"),
            make_attempt("b", "coordinator", 0.0, 10.0),
        ]
        before = copy.deepcopy(attempts)
        team_metrics.summarize(attempts, 0.0, 10.0)
        self.assertEqual(attempts, before)
        # repeated calls stay consistent and do not degrade the input
        first = team_metrics.summarize(attempts, 0.0, 10.0)
        second = team_metrics.summarize(attempts, 0.0, 10.0)
        self.assertEqual(first, second)
        self.assertEqual(attempts, before)


class RoundingTest(unittest.TestCase):
    def test_timing_rounded_to_three_decimals(self):
        third = 10.0 / 3.0  # 3.3333333...
        attempts = [make_attempt("a", "codex", 0.0, third)]
        result = team_metrics.summarize(attempts, 0.0, 20.0)
        self.assertEqual(result["worker_s"], 3.333)
        self.assertEqual(result["by_agent"]["codex"]["seconds"], 3.333)
        self.assertEqual(result["wall_s"], 20.0)

    def test_launch_rounded(self):
        attempts = [make_attempt("a", "codex", 0.0, 10.0, ready=1.0 / 3.0)]
        result = team_metrics.summarize(attempts, 0.0, 10.0)
        self.assertEqual(result["launch_s"], 0.333)

    def test_tail_rounded(self):
        attempts = [make_attempt("a", "codex", 0.0, 1.0 / 3.0)]
        result = team_metrics.summarize(attempts, 0.0, 2.0)
        self.assertEqual(result["tail_s"], round(2.0 - 1.0 / 3.0, 3))


class RandomizedCrossCheckTest(unittest.TestCase):
    """Cross-check sweep-line results against brute force on random inputs."""

    def test_overlap_metrics_match_brute_force(self):
        rng = random.Random(20261221)
        run_start, run_end = 0.0, 100.0
        for _ in range(60):
            attempts = []
            intervals = []
            for i in range(rng.randint(0, 8)):
                s = rng.uniform(0.0, 90.0)
                length = rng.choice([0.0, 0.5, rng.uniform(0.1, 20.0)])
                e = min(s + length, run_end)
                agent = rng.choice(["codex", "claude", "coordinator", "opencode2"])
                kind = rng.choice(["work", "integration", "verification",
                                   "review", "research"])
                record = make_attempt("r%d" % i, agent, s, e, kind=kind)
                if rng.random() < 0.5:
                    record["ready"] = rng.uniform(s, e)
                attempts.append(record)
                intervals.append((s, e))

            result = team_metrics.summarize(attempts, run_start, run_end)
            parallel, peak, union = brute_force(intervals)
            self.assertEqual(result["parallel_s"], round(parallel, 3))
            self.assertEqual(result["peak"], peak)
            self.assertEqual(result["idle_s"], round(run_end - run_start - union, 3))

            worker_seconds = sum(
                e - s for (s, e), a in zip(intervals, attempts)
                if a["agent"] != "coordinator")
            self.assertEqual(result["worker_s"], round(worker_seconds, 3))

            integration = brute_force([
                (s, e) for (s, e), a in zip(intervals, attempts)
                if a["kind"] == "integration"])[2]
            verification = brute_force([
                (s, e) for (s, e), a in zip(intervals, attempts)
                if a["kind"] == "verification"])[2]
            self.assertEqual(result["integration_s"], round(integration, 3))
            self.assertEqual(result["verify_s"], round(verification, 3))

            samples = [a["ready"] - a["started"] for a in attempts
                       if a.get("ready") is not None]
            if samples:
                self.assertEqual(result["launch_s"], round(sum(samples), 3))
                self.assertEqual(result["launch_n"], len(samples))
            else:
                self.assertIsNone(result["launch_s"])
                self.assertEqual(result["launch_n"], 0)

            workers = [a for a in attempts if a["agent"] != "coordinator"]
            if workers:
                self.assertEqual(
                    result["tail_s"],
                    round(run_end - max(a["ended"] for a in workers), 3))
            else:
                self.assertIsNone(result["tail_s"])


class InvalidInputTest(unittest.TestCase):
    def test_run_window_invalid(self):
        with self.assertRaises(ValueError):
            team_metrics.summarize([], 10.0, 5.0)       # started > finished
        with self.assertRaises(ValueError):
            team_metrics.summarize([], True, 10.0)       # bool started
        with self.assertRaises(ValueError):
            team_metrics.summarize([], 0.0, True)        # bool finished
        with self.assertRaises(ValueError):
            team_metrics.summarize([], float("nan"), 10.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize([], 0.0, float("inf"))
        with self.assertRaises(ValueError):
            team_metrics.summarize([], float("-inf"), 10.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize([], "0", 10.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize([], None, 10.0)

    def test_attempts_container_invalid(self):
        for bad in (None, "abc", {"id": "a"}, 5, 5.0):
            with self.assertRaises(ValueError):
                team_metrics.summarize(bad, 0.0, 10.0)

    def test_attempt_element_not_a_dict(self):
        for bad in (None, 5, "attempt", ["id"]):
            with self.assertRaises(ValueError):
                team_metrics.summarize([bad], 0.0, 10.0)

    def test_attempt_outside_run_window(self):
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", -1.0, 5.0)], 0.0, 10.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", 2.0, 11.0)], 0.0, 10.0)

    def test_attempt_started_after_ended(self):
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", 5.0, 4.0)], 0.0, 10.0)

    def test_ready_outside_attempt_window(self):
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", 5.0, 10.0, ready=4.9)], 0.0, 20.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", 5.0, 10.0, ready=10.1)], 0.0, 20.0)

    def test_bool_or_nonfinite_attempt_timestamps_rejected(self):
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", True, 5.0)], 0.0, 10.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", 0.0, False)], 0.0, 10.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", 0.0, 5.0, ready=True)], 0.0, 10.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", 0.0, 5.0, ready=float("nan"))],
                0.0, 10.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", 0.0, 5.0, ready=float("inf"))],
                0.0, 10.0)
        with self.assertRaises(ValueError):
            team_metrics.summarize(
                [make_attempt("a", "codex", "0", 5.0)], 0.0, 10.0)

    def test_missing_required_keys(self):
        for key in ("id", "agent", "started", "ended", "outcome"):
            record = make_attempt("a", "codex", 0.0, 5.0)
            del record[key]
            with self.assertRaises(ValueError):
                team_metrics.summarize([record], 0.0, 10.0)

    def test_bad_id(self):
        with self.assertRaises(ValueError):  # empty id
            team_metrics.summarize(
                [make_attempt("", "codex", 0.0, 5.0)], 0.0, 10.0)
        with self.assertRaises(ValueError):  # non-string id
            team_metrics.summarize(
                [make_attempt(7, "codex", 0.0, 5.0)], 0.0, 10.0)
        with self.assertRaises(ValueError):  # duplicate id
            team_metrics.summarize([
                make_attempt("a", "codex", 0.0, 5.0),
                make_attempt("a", "claude", 5.0, 8.0),
            ], 0.0, 10.0)

    def test_bad_agent(self):
        for bad in ("", None, 5, True):
            with self.assertRaises(ValueError):
                team_metrics.summarize(
                    [make_attempt("a", bad, 0.0, 5.0)], 0.0, 10.0)

    def test_bad_outcome(self):
        for bad in (None, 5, True, ["accepted"]):
            with self.assertRaises(ValueError):
                team_metrics.summarize(
                    [make_attempt("a", "codex", 0.0, 5.0, outcome=bad)],
                    0.0, 10.0)

    def test_bad_kind(self):
        for bad in ("bogus", None, 5, True, ["work"]):
            with self.assertRaises(ValueError):
                team_metrics.summarize(
                    [make_attempt("a", "codex", 0.0, 5.0, kind=bad)],
                    0.0, 10.0)


if __name__ == "__main__":
    unittest.main()