"""Common offline acceptance for the three delivery paths. No Orca or account access."""

import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


def run_example():
    return dict(
        status="accepted",
        first_pass=True,
        wall_s=20.0,
        id="PRIVATE_ID",
        note="PRIVATE_NOTE",
        timeline=[
            {"start_s": 6, "end_s": 10, "block": "PRIVATE_BLOCK"},
            {"start_s": 1, "end_s": 4},
            {"start_s": 4, "end_s": 9},
            {"start_s": 5, "end_s": 8},
            {"start_s": 14, "end_s": 14},
        ],
        usage=[
            {
                "agent": "kimi",
                "billing": "subscription",
                "attempts": 2,
                "pool": "PRIVATE_POOL",
                "observed": {
                    "cost": 0,
                    "quota_used_pct": 123.4567,
                    "PRIVATE_METRIC": 8,
                    "cache_tokens": 45,
                },
                "samples": {"cost": 2, "quota_used_pct": 1, "PRIVATE_METRIC": 1, "cache_tokens": 2},
            },
            {"agent": "kimi", "billing": "subscription", "attempts": 1},
            {
                "agent": "PRIVATE_NAME",
                "billing": "PRIVATE_MODE",
                "attempts": 1,
                "observed": {"input_tokens": 123, "output_tokens": 0},
                "samples": {"input_tokens": 1, "output_tokens": 1},
            },
        ],
    )


def expected_summary():
    return dict(
        wall_s=20,
        status="accepted",
        first_pass=True,
        attempts=5,
        work_s=15,
        busy_s=9,
        parallel_s=4,
        peak=3,
        tail_s=6,
    )


def expected_sources():
    return [
        dict(
            agent="kimi",
            billing="subscription",
            attempts=2,
            metrics=dict(
                cost=dict(value=0, samples=2, complete=True),
                quota_used_pct=dict(value=123.4567, samples=1, complete=False),
                cache_tokens=dict(value=45, samples=2, complete=True),
            ),
        ),
        dict(agent="kimi", billing="subscription", attempts=1, metrics={}),
        dict(
            agent="other",
            billing="other",
            attempts=1,
            metrics=dict(
                input_tokens=dict(value=123, samples=1, complete=True),
                output_tokens=dict(value=0, samples=1, complete=True),
            ),
        ),
    ]


def comparison():
    a = dict(expected_summary(), sources=expected_sources())
    b = dict(a, wall_s=25, tail_s=11, first_pass=False)
    return dict(before=a, after=b, accepted=True, speedup=0.8, saved_s=-5, saved_pct=-25)


class Timing(unittest.TestCase):
    def test_summary_raw_unchanged(self):
        run = run_example()
        self.assertEqual(timing.summarize(run), expected_summary())
        self.assertEqual(run, run_example())

    def test_touching_empty_and_zero(self):
        for intervals, expected in [
            ([], (0, 0, 0, 0, 20)),
            ([(0, 1), (1, 2), (1, 1)], (2, 2, 0, 1, 18)),
            ([(2, 2), (3, 3)], (0, 0, 0, 0, 17)),
            ([(5, 10)] * 5, (25, 5, 5, 5, 10)),
        ]:
            raw = dict(run_example(), timeline=[dict(start_s=a, end_s=b) for a, b in intervals])
            r = timing.summarize(raw)
            self.assertEqual(
                tuple(r[k] for k in ("work_s", "busy_s", "parallel_s", "peak", "tail_s")), expected
            )

    def test_independent_random_oracle(self):
        rng = random.Random(2121)
        for _ in range(96):
            spans = [
                sorted([rng.randrange(81), rng.randrange(81)]) for _ in range(rng.randrange(35))
            ]
            rows = [dict(start_s=i / 4, end_s=j / 4) for i, j in spans]
            levels = [sum(i <= t < j for i, j in spans) for t in range(80)]
            r = timing.summarize(dict(run_example(), timeline=rows))
            self.assertEqual(r["attempts"], len(rows))
            self.assertEqual(r["work_s"], sum(levels) / 4)
            self.assertEqual(r["busy_s"], sum(c > 0 for c in levels) / 4)
            self.assertEqual(r["parallel_s"], sum(c > 1 for c in levels) / 4)
            self.assertEqual(r["peak"], max(levels))
            self.assertEqual(r["tail_s"], 20 - max((j / 4 for i, j in spans), default=0))

    def test_single_rounding(self):
        rows = [dict(start_s=0, end_s=0.00041)] * 10
        r = timing.summarize(dict(run_example(), timeline=rows, wall_s=1.123456))
        self.assertEqual(r["wall_s"], 1.123456)
        self.assertEqual(r["work_s"], 0.004)
        self.assertEqual(r["tail_s"], 1.123)

    def test_invalid_metadata(self):
        for value in (
            None,
            [],
            {},
            {"wall_s": 1},
            True,
            dict(run_example(), status="working"),
            dict(run_example(), first_pass=1),
            dict(run_example(), timeline={}),
            *[dict(run_example(), wall_s=t) for t in (0, -1, True, math.nan, math.inf, 1e13, "3")],
        ):
            with self.subTest(value=str(value)[:35]):
                with self.assertRaises(ValueError):
                    timing.summarize(value)

    def test_invalid_interval(self):
        for b in [None, {}, 4, {"start_s": 1}] + [
            dict(start_s=i, end_s=j)
            for i, j in [
                (0, 21),
                (0, True),
                (-1, 2),
                (None, 1),
                (2, 1),
                (math.nan, 2),
                (0, math.inf),
            ]
        ]:
            with self.subTest(interval=b):
                with self.assertRaises(ValueError):
                    timing.summarize(dict(run_example(), timeline=[b]))

    def test_large_intervals(self):
        rows = [dict(start_s=i, end_s=i + 2) for i in range(30000)]
        r = timing.summarize(dict(run_example(), wall_s=31000, timeline=rows))
        self.assertEqual(
            (r["work_s"], r["busy_s"], r["parallel_s"], r["peak"]), (60000, 30001, 29999, 2)
        )


class Usage(unittest.TestCase):
    def test_sources_filtering_coverage_order(self):
        run = run_example()
        self.assertEqual(quota.sources(run), expected_sources())
        self.assertEqual(run, run_example())
        self.assertEqual(quota.sources({}), [])

    def test_every_agent_and_billing(self):
        for agent, billing in zip(
            ("codex", "cursor", "kimi", "coordinator", "opencode2"),
            ("metered", "subscription", "unknown", "current", "local"),
        ):
            row = dict(agent=agent, billing=billing, attempts=1)
            self.assertEqual(quota.sources(dict(usage=[row])), [dict(row, metrics={})])

    def test_invalid_structure(self):
        row = dict(agent="cursor", billing="subscription", attempts=3)
        values = [
            True,
            {},
            None,
            dict(row, agent=""),
            dict(row, billing=""),
            dict(row, observed=[]),
            dict(row, samples=None),
            dict(row, agent=0),
            dict(row, billing=[]),
        ]
        values += [dict(row, attempts=n) for n in (0, -1, False, 1.0, 1.2, 10**13)]
        for run in [None, [], {"usage": None}, {"usage": {}}] + [dict(usage=[v]) for v in values]:
            with self.subTest(value=run):
                with self.assertRaises(ValueError):
                    quota.sources(run)

    def test_invalid_sample_count(self):
        row = run_example()["usage"][0]
        for n in (None, 0, -1, 1.0, False, 3, "1"):
            with self.subTest(samples=n):
                with self.assertRaises(ValueError):
                    quota.sources(
                        dict(usage=[dict(row, observed={"cost": 1}, samples={"cost": n})])
                    )

    def test_invalid_metric_values(self):
        row = run_example()["usage"][1]
        for key in ("cost", "input_tokens", "quota_used_pct", "output_tokens", "cache_tokens"):
            for value in [math.inf, math.nan, 10**13, "2", -1, None, False] + (
                [1.5] if "tokens" in key else []
            ):
                with self.subTest(key=key, value=value):
                    with self.assertRaises(ValueError):
                        quota.sources(
                            dict(usage=[dict(row, observed={key: value}, samples={key: 1})])
                        )

    def test_partial_pairs(self):
        for name in ("observed", "samples"):
            with self.assertRaises(ValueError):
                quota.sources(dict(usage=[dict(run_example()["usage"][1], **{name: {"cost": 1}})]))


class Report(unittest.TestCase):
    def setUp(self):
        self.first = run_example()
        self.second = dict(run_example(), wall_s=25, first_pass=False)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.paths = [self.path / "PRIVATE BEFORE.json", self.path / "PRIVATE AFTER.json"]
        for dest, data in zip(self.paths, (self.first, self.second)):
            dest.write_text(json.dumps(data))

    def test_slowdown_and_privacy(self):
        self.assertEqual(compare.compare(self.first, self.second), comparison())
        self.assertEqual(self.first, run_example())
        self.assertEqual(self.second, dict(run_example(), wall_s=25, first_pass=False))

    def test_precision(self):
        a, b = 1.00047, 0.88883
        raw = dict(run_example(), wall_s=a, timeline=[])
        result = compare.compare(raw, dict(raw, wall_s=b))
        self.assertEqual(result["speedup"], round(a / b, 3))
        self.assertEqual(result["saved_s"], round(a - b, 3))
        self.assertEqual(result["saved_pct"], round(100 * (a - b) / a, 3))

    def test_block_defect_and_aborted(self):
        for status in ("aborted", "defect"):
            bad = dict(self.first, status=status, first_pass=False)
            for a, b in ((bad, self.second), (self.second, bad)):
                result = compare.compare(a, b)
                self.assertIs(result["accepted"], False)
                for name in ("speedup", "saved_s", "saved_pct"):
                    self.assertIsNone(result[name])

    def test_forward_errors(self):
        for bad in (None, dict(self.first, wall_s=0), dict(self.first, usage=[42])):
            with self.assertRaises(ValueError):
                compare.compare(self.first, bad)

    def invoke(self, *args):
        proc = subprocess.run(
            [sys.executable, "-B", str(folder / "compare.py"), *args],
            cwd=self.path,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertNotIn("PRIVATE", proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc

    def test_json_stdout(self):
        p = self.invoke(*self.paths)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stderr, "")
        self.assertEqual(json.loads(p.stdout), comparison())
        for f, obj in zip(self.paths, (self.first, self.second)):
            self.assertEqual(f.read_text(), json.dumps(obj))
        self.assertEqual(set(self.path.iterdir()), set(self.paths))

    def test_markdown(self):
        p = self.invoke(*self.paths, "--markdown")
        self.assertEqual(p.returncode, 0)
        self.assertFalse(p.stderr)
        report = p.stdout.replace("\\_", "_").replace("−", "-").replace(",", ".")
        self.assertTrue(report.startswith("# Сравнение запусков"))
        for value in (
            "quota_used_pct",
            "input_tokens",
            "cache_tokens",
            "output_tokens",
            "cost",
            "123.4567",
            "kimi",
            "1/2",
            "0.8",
            "-25",
            "-5",
        ):
            self.assertIn(value, report.replace(" ", ""))
        self.paths[0].write_text(json.dumps(dict(self.first, status="defect", first_pass=False)))
        p = self.invoke(*self.paths, "--markdown")
        self.assertEqual(p.returncode, 0)
        self.assertIn("Нет сравнения", p.stdout)

    def test_errors(self):
        for args in (
            (),
            self.paths[:1],
            (*self.paths, "--PRIVATE"),
            (*self.paths, "PRIVATE"),
            (*self.paths[:1], "PRIVATE.json"),
        ):
            self.assert_error(*args)
        for raw in (b'{"PRIVATE":', b"\xff", b'{"id":"PRIVATE"}', b"null", b"[]"):
            self.paths[1].write_bytes(raw)
            self.assert_error(*self.paths)

    def assert_error(self, *args):
        p = self.invoke(*args)
        self.assertEqual(p.returncode, 2)
        self.assertFalse(p.stdout)
        self.assertTrue(0 < len(p.stderr.strip()) <= 300)
        self.assertNotIn(str(self.path), p.stderr)


class SubmittedTests(unittest.TestCase):
    def test_authors_tests(self):
        tests = unittest.defaultTestLoader.loadTestsFromName("test_compare")
        self.assertGreaterEqual(tests.countTestCases(), 10)
        p = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "test_compare"],
            cwd=folder,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(p.returncode, 0, p.stderr[-1500:])


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(folder))
    names = {"sweep": Timing, "ledger": Usage, "report": Report, "tests": SubmittedTests}
    names_to_run = sys.argv[2:] or list(names)
    if "sweep" in names_to_run:
        import timing
    if "ledger" in names_to_run:
        import quota
    if "report" in names_to_run:
        import compare
    suite = unittest.TestSuite(
        unittest.defaultTestLoader.loadTestsFromTestCase(names[n]) for n in names_to_run
    )
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(not result.wasSuccessful())
