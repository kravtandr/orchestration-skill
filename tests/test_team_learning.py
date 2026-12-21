"""Forecasts must remain distinct from observations and conditional on comparable work."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import team_history as ledger
import team_plan as planner

from tests.test_team_flow import TeamFixture, block, workload


class Learning(TeamFixture):
    def forecast(self, source, prior=None):
        doc, private = planner.normalize(source)
        return planner.compare(doc, private, self.conf, self.snap, prior=prior, native_slots=2)

    def test_history_matters_only_at_matching_threshold_and_cannot_be_evaded_by_alias(self):
        source = workload(
            block(via="coordinator"), block("checks", 45, role="tests", targets=["new-tests.py"])
        )
        initial = self.forecast(source)
        self.assertEqual(initial["recommended"], "tests")
        sig = initial["plans"]["tests"]["signature"]
        self.assertEqual(sig, initial["plans"]["parallel"]["signature"])
        prior = {sig: dict(n=2, median_ratio=2.0, first_pass_pct=100)}
        second = self.forecast(source, prior)
        self.assertEqual(second["plans"]["tests"]["source"], "estimates")
        prior[sig]["n"] = 3
        third = self.forecast(source, prior)
        self.assertEqual(third["recommended"], "solo")
        for key in ("tests", "parallel"):
            self.assertEqual(third["plans"][key]["source"], "project_ratio")
            self.assertEqual(third["plans"][key]["expected_s"], 154.0)
            self.assertLess(third["plans"][key]["delta_vs_solo_s"], 0)
        prior[sig].update(median_ratio=0.6, first_pass_pct=66.7)
        self.assertEqual(self.forecast(source, prior)["recommended"], "solo")
        prior[sig].update(first_pass_pct=100)
        self.assertEqual(self.forecast(source, prior)["recommended"], "tests")
        source["blocks"][0].update(brief="new text", id="renamed")
        self.assertEqual(self.forecast(source, prior)["plans"]["tests"]["source"], "project_ratio")
        for field, value in (
            ("language", "javascript"),
            ("context_tokens", 8000),
            ("complexity", "high"),
        ):
            source["blocks"][0][field] = value
            self.assertEqual(self.forecast(source, prior)["plans"]["tests"]["source"], "estimates")
            del source["blocks"][0][field]

    def test_actual_wall_median_corrections_defect_and_sane_aggregate(self):
        source = workload(block(via="coordinator"))
        ids = []
        for i in range(3):
            tid = self.start(source)
            ids.append(tid)
            job = self.team("launch", tid, doc=source)["results"]["logic"]["job"]
            self.team("done", tid, job, "--outcome", "accepted", "--corrections", str(int(i == 1)))
            self.team("finish", tid, check=[sys.executable, "-B", "-c", "pass"])
        run = self.team("stats", ids[-1])
        self.assertTrue(run["comparable"])
        samples = self.team("stats")[0]
        self.assertEqual(samples["first_pass_pct"], 66.7)
        self.assertEqual(samples["n"], 3)
        history = ledger.prior(self.db, 45)
        row = next(iter(history.values()))
        self.assertAlmostEqual(row["median_ratio"], samples["median_s"] / 70)
        self.assertEqual(self.team("plan", doc=source)["plans"]["solo"]["source"], "project_ratio")
        self.call("record", job, "--outcome", "defect")
        self.assertEqual(self.team("stats", ids[-1])["status"], "defect")
        self.assertEqual(self.team("plan", doc=source)["plans"]["solo"]["source"], "estimates")
        self.assertEqual(self.team("stats")[0]["outcomes"], {"defect": 1, "accepted": 2})

    def test_explicit_duration_and_workload_choose_host_when_worthwhile(self):
        source = workload(block(seconds=100, estimates_s={"codex": 3}))
        result = self.forecast(source)
        self.assertEqual(result["recommended"], "parallel")
        self.assertEqual(result["plans"]["parallel"]["expected_s"], 18.0)
        self.assertEqual(result["plans"]["parallel"]["assignment"]["logic"]["agent"], "codex")
        source["blocks"][0]["seconds"] = 2
        self.assertEqual(self.forecast(source)["recommended"], "solo")

    def test_specialized_modes_priority_and_native_slot(self):
        for key, role in (("review", "review"), ("research", "research")):
            source = workload(block(via="coordinator"), block("opinion", role=role, via="native"))
            self.assertEqual(self.forecast(source)["recommended"], key)
            self.assertIsNone(self.forecast(dict(source, local_only=True))["recommended"])
            self.snap["workload"]["native_in_session"] = 2
            self.assertIsNone(self.forecast(source)["recommended"])
            self.snap["workload"]["native_in_session"] = 0

    def test_only_one_local_job_can_start_when_another_is_active(self):
        self.snap["local"]["active"] = 1.0
        source = workload(*(block(key, role="research", via="ask") for key in ("a", "b")))
        model = self.conf["routes"]["opencode2"]["configured"]
        with patch("verification.inspect_local", return_value={"model": model}):
            plan = self.forecast(source)
            self.assertEqual(plan["capacity"]["local"], 1)
            self.assertEqual(plan["plans"]["research"]["peak_local"], 1)
            self.assertEqual(plan["plans"]["research"]["duration_s"], 140)
            state = self.team("next", self.start(source))
            self.assertEqual(state["ready"], ["a"])
            self.assertIn("local_capacity", state["blocked"]["b"])

    def test_auto_spreads_wide_ready_wave_instead_of_waiting_for_local_generation(self):
        source = workload(*(block(f"r{i}", role="research", via="worker") for i in range(135)))
        result = self.forecast(source)
        plan = result["plans"]["research"]
        self.assertIsNone(result["capacity"]["workers"])
        self.assertEqual(plan["peak_parallel"], 135)
        self.assertEqual(plan["peak_local"], 2)
        self.assertEqual(plan["duration_s"], 75)
        self.assertTrue(
            all(row["start_s"] == 0 for row in plan["timeline"] if row["id"] != "verify:all")
        )
        self.assertTrue({"codex", "kimi"} <= set(c["agent"] for c in plan["assignment"].values()))
        self.assertEqual(len(self.team("next", self.start(source))["ready"]), 135)

    def test_explicit_local_work_waits_even_with_idle_subscriptions(self):
        source = workload(
            *(
                block(f"r{i}", role="research", via="worker", **pin)
                for i, pin in enumerate([dict(local_only=True), dict(agent="opencode2")] * 4)
            )
        )
        result = self.forecast(source)["plans"]["research"]
        self.assertTrue(result["eligible"])
        self.assertEqual(result["peak_parallel"], 2)
        self.assertEqual(result["duration_s"], 270)
        self.assertEqual({c["agent"] for c in result["assignment"].values()}, {"opencode2"})

    def test_queue_does_not_override_quota_constraints_or_use_slower_cloud(self):
        for quota in self.snap["limits"].values():
            for window in quota["windows"].values():
                window.update(left_pct=0, usable=0, risk="exhausted")
        source = workload(*(block(f"r{i}", role="research", via="worker") for i in range(5)))
        limited = self.forecast(source)["plans"]["research"]
        self.assertEqual(limited["peak_parallel"], 2)
        self.assertTrue(all(c["agent"] == "opencode2" for c in limited["assignment"].values()))
        # Only a much slower subscription is available again.
        self.snap["limits"]["codex"]["windows"]["weekly"].update(
            left_pct=70, usable=58, risk="safe"
        )
        for b in source["blocks"]:
            b["estimates_s"] = {"codex": 800}
        self.assertEqual(self.forecast(source)["plans"]["research"]["peak_parallel"], 2)

    def test_critical_path_includes_child_transfer_and_final_acceptance(self):
        doc = workload(
            block("edit", via="child", agent="codex", targets=["new-source.py"]),
            block("review", role="review", via="native", after=["edit"]),
            require_review=True,
        )
        plan = self.forecast(doc)["plans"]["parallel"]
        self.assertEqual(plan["critical_path"], ["edit", "merge:edit", "review", "verify:all"])
        self.assertEqual(plan["duration_s"], 147)
        with patch("team_plan.child_available", return_value=False):
            out = self.forecast(doc)
            self.assertIsNone(out["recommended"])
            self.assertIn("dirty_child_or_no_head", out["exclusions"]["edit"])

    def test_handbook_manifest_is_parseable_and_does_not_launch(self):
        path = Path(__file__).resolve().parents[1] / "adaptive-orchestrator/references/teams.md"
        example = json.loads(path.read_text().split("```json\n")[1].split("```")[0])
        self.assertIsNotNone(self.team("plan", doc=example)["recommended"])
        self.assertFalse(ledger.open_runs(self.db))
