"""Guard the separate, anonymized CLI study and the timeline displayed in the guide."""

import copy
import json
from unittest import TestCase

from study.parallelism import mutations, replay
from tools import sync_site


class ParallelStudy(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = replay.snapshot()
        cls.runs = cls.data["runs"]

    def test_originals_and_methods_are_pinned(self):
        replay.verify_files(self.data)
        changed = copy.deepcopy(self.data)
        changed["runs"]["solo"]["files"]["timing.py"] = "edited"
        with self.assertRaisesRegex(ValueError, "Changed file"):
            replay.verify_files(changed)
        self.assertEqual(self.data["checks"], 21)
        for run in self.runs.values():
            self.assertEqual(run["status"], "accepted")
            self.assertEqual(set(run["mutations"]), set(mutations.CASES))
            self.assertGreaterEqual(run["authors_tests"], 10)

    def test_assignments_and_dependencies(self):
        four = self.runs["four"]
        serial = self.runs["serial"]
        for key, run in self.runs.items():
            plan = run["plan"]["blocks"]
            self.assertEqual(run["peak"], 1 if key in ("solo", "serial") else 4)
            jobs = {r["block"]: r for r in run["timeline"]}
            self.assertEqual(set(plan), set(jobs))
            for block, spec in plan.items():
                job = jobs[block]
                if key == "adaptive":
                    self.assertNotIn("agent", spec)
                else:
                    self.assertEqual(spec["agent"], job["agent"])
                for parent in spec.get("after", []):
                    self.assertLessEqual(jobs[parent]["approved_s"], job["start_s"])
                self.assertEqual(job["proof"], "launch" if job["agent"] == "cursor" else "verified")
                self.assertTrue(
                    0 <= job["start_s"] <= job["end_s"] <= job["approved_s"] <= run["wall_s"]
                )
        self.assertEqual(
            four["plan"]["blocks"],
            {
                k: {a: b for a, b in v.items() if a != "after"}
                for k, v in serial["plan"]["blocks"].items()
            },
        )
        self.assertEqual(
            {r["agent"] for r in four["timeline"]}, {"codex", "cursor", "kimi", "opencode2"}
        )
        self.assertEqual(len({r["agent"] for r in self.runs["adaptive"]["timeline"]}), 3)
        self.assertEqual(sum(len(r["timeline"]) for r in self.runs.values()), 13)

    def test_report_boundaries_and_intersections(self):
        for run in self.runs.values():
            rows = run["timeline"]
            times = sorted({row[k] for row in rows for k in ("start_s", "end_s")})
            # Independent endpoint partition, using published millisecond offsets.
            simultaneous = 0
            for start, end in zip(times, times[1:]):
                count = sum(row["start_s"] <= start < row["end_s"] for row in rows)
                if count >= 2:
                    simultaneous += end - start
            self.assertAlmostEqual(simultaneous, run["parallel_s"], delta=0.003)
            self.assertEqual(max(r["end_s"] for r in rows + run["followups"]), run["last_report_s"])
            self.assertLessEqual(run["last_report_s"], run["wall_s"])
            jobs = {r["block"]: r for r in rows}
            for repair in run["followups"]:
                job = jobs[repair["block"]]
                self.assertEqual(job["outcome"], "reworked")
                self.assertTrue(
                    job["end_s"] <= repair["start_s"] <= repair["end_s"] <= job["approved_s"]
                )
            for event in run["interruptions"]:
                job = jobs[event["block"]]
                self.assertTrue(job["start_s"] < event["observed_s"] < job["end_s"])
        self.assertEqual(self.runs["four"]["interruptions"][0]["reason"], "output_limit")

    def test_sanitized_site_and_archive(self):
        public = sync_site.parallelism()
        for payload in [public, self.data]:
            text = json.dumps(payload, allow_nan=False)
            for key in [
                "/Users/",
                "/tmp/",
                "ctx_",
                "task_",
                "dispatchId",
                "workspace",
                '"account"',
                '"pool"',
                '"brief"',
                '"remaining"',
            ]:
                self.assertNotIn(key, text)
        for key in [
            "usage",
            "metrics",
            "model",
            "files",
            "plan",
            "observed",
            "input_tokens",
            "cost",
        ]:
            self.assertNotIn('"' + key + '":', json.dumps(public))
        for arm, run in self.runs.items():
            record = public["runs"][arm]
            self.assertEqual(record["wall_s"], run["wall_s"])
            self.assertEqual(record["detected"], sum(run["mutations"].values()))
            self.assertEqual(len(record["timeline"]), len(run["timeline"]))
            for shown, actual in zip(record["timeline"], run["timeline"]):
                self.assertEqual(shown["execution_s"], actual["metrics"]["execution_s"])

    def test_real_defects_are_distinct_from_seeded_mutations(self):
        controls = json.loads((replay.ROOT / "crosscheck.json").read_text(encoding="utf-8"))
        published = sync_site.parallelism()["runs"]
        self.assertEqual(set(controls), set(self.runs))
        for arm, row in controls.items():
            self.assertEqual(row["accepted_build_failures"], {k: [] for k in self.runs})
            self.assertEqual(set(row["original_defect_failures"]), set(self.data["originals"]))
            self.assertEqual(published[arm]["detected"], 10)
            self.assertEqual(published[arm]["caught_timing"], arm in ("solo", "adaptive"))
            self.assertFalse(published[arm]["caught_markdown"])
            qwen = [t for t in self.runs[arm]["timeline"] if t["agent"] == "opencode2"]
            if qwen:
                for metric in ("execution_s", "stream_tps"):
                    self.assertEqual(published[arm]["qwen"][metric], qwen[0]["metrics"][metric])
            else:
                self.assertIsNone(published[arm]["qwen"])

    def test_real_cli_runs_and_missing_counters(self):
        baseline, team = self.runs["solo"], self.runs["adaptive"]
        report = replay.compare("solo", baseline, team)
        self.assertEqual(report["speedup"], round(baseline["wall_s"] / team["wall_s"], 3))
        self.assertLess(report["saved_s"], 0)
        cursor = [r for r in report["after"]["sources"] if r["agent"] == "cursor"]
        self.assertEqual(cursor[0]["metrics"], {})
        self.assertEqual(cursor[0]["attempts"], 2)
        self.assertTrue(
            replay.compare("solo", baseline, team, markdown=True).startswith("# Сравнение запусков")
        )
