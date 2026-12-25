"""Offline decision regressions. No providers, personal usage or wall-time claims."""

import json
from unittest.mock import patch

from tests.test_delivery_policy import parts
from tests.test_outcome_policy import manifests
from tests.test_team_flow import TeamFixture, block, workload
import team_history
import team_policy


class V2(TeamFixture):
    def setUp(self):
        super().setUp()
        child = patch("team_plan.child_available", return_value=True)
        child.start()
        self.addCleanup(child.stop)

    def test_brief_is_a_projection_not_another_policy(self):
        for command in ("status", "recommend"):
            for flags in (
                ("--independent",),
                ("--critical", "--priority", "quota"),
                ("--local-only",),
            ):
                args = [command, "--kind", "tests", *flags]
                full = self.call(*args)
                small = self.call(*args, "--brief")
                self.assertLess(len(json.dumps(small)), len(json.dumps(full)))
                self.assertNotIn("windows", json.dumps(small))
                if command == "status":
                    self.assertEqual(set(small), {"advice", "open_teams", "cleanup_pending"})
                    small, full = small["advice"], full["advice"]
                for k in (
                    "recommended",
                    "strategy",
                    "checks",
                    "guard_count",
                    "excluded",
                    "incomplete",
                ):
                    self.assertEqual(small[k], full[k])
                for a, b in zip(small["candidates"], full["candidates"]):
                    self.assertEqual(a["warnings"], b["warnings"])
                    self.assertEqual(a["agent"], b["agent"])
                    self.assertEqual("dispatch_args" in a, a["agent"] == small["recommended"])
        self.assertFalse(team_history.open_runs(self.db))

    def test_missing_or_imprecise_whole_estimate_does_not_force_a_team(self):
        split, _ = manifests()
        for b in split["blocks"]:
            b["via"] = "auto"
        for goal in ("balanced", "speed", "quota"):
            for sec in (None, 130, 209, 210, 211, 220):
                doc = dict(split, priority=goal)
                if sec:
                    doc["solo_s"] = sec
                d = self.team("plan", doc=doc)["decision"]
                self.assertEqual(d["recommended"], "solo")
                self.assertEqual(d["whole_work_s"], sec)
                self.assertGreater(d["required_gain_s"], d["margin_s"])
            decision = self.team("plan", doc=dict(split, solo_s=500, priority=goal))["decision"]
            self.assertEqual(decision["recommended"], "parallel")
            self.assertGreater(decision["gain_s"], decision["required_gain_s"])

    def test_second_manifest_preserves_fast_host_and_launch_contract(self):
        split, one = manifests(solo_s=20)
        for b in split["blocks"]:
            b["via"] = "auto"
        path = self.manifest.with_name("author.json")
        path.write_text(json.dumps(one))
        args = ["--single-file", str(path)]
        result = self.team("plan", *args, doc=split)
        self.assertEqual(result["comparison"]["decision"]["recommended"], "single")
        self.assertEqual(result["selection"], dict(manifest="file", strategy="solo"))
        started = self.team("start", *args, doc=split)
        self.assertEqual(started["strategy"], "solo")
        preview = self.team("launch", started["team"], *args, "--dry-run", doc=split)
        self.assertFalse(preview["results"])
        self.assertFalse(team_history.jobs(self.db, started["team"]))

    def test_slower_local_block_can_fit_without_delaying_integration(self):
        for goal in ("balanced", "quota", "speed"):
            raw = parts(coupling="independent", priority=goal)
            raw["blocks"][0].update(via="coordinator", seconds=150)
            raw["blocks"][1]["estimates_s"] = {"opencode2": 100}
            plan = self.team("plan", doc=raw)["plans"]["tests"]
            self.assertEqual(plan["local_blocks"], [] if goal == "speed" else ["suite"])
            self.assertEqual(plan["duration_s"], 167)
            for seconds in (139, 180):
                raw["blocks"][1]["estimates_s"]["opencode2"] = seconds
                plan = self.team("plan", doc=raw)["plans"]["tests"]
                self.assertFalse(plan["local_blocks"])
                self.assertEqual(plan["duration_s"], 167)

    def test_long_local_task_does_not_prevent_a_short_offload(self):
        for goal in ("balanced", "quota"):
            raw = workload(
                block("core", 150, via="coordinator"),
                block(
                    "heavy", 70, role="tests", targets=["heavy.py"], estimates_s={"opencode2": 300}
                ),
                block(
                    "small", 30, role="tests", targets=["small.py"], estimates_s={"opencode2": 60}
                ),
                priority=goal,
                coupling="independent",
            )
            p = self.team("plan", doc=raw)["plans"]["tests"]
            self.assertEqual(p["local_blocks"], ["small"])
            self.assertEqual(p["subscription_blocks"], ["heavy"])
            self.assertEqual(p["duration_s"], 174)

    def test_busy_or_unknown_local_load_not_promoted_as_spare(self):
        raw = parts(coupling="independent", priority="quota")
        raw["blocks"][0]["via"] = "coordinator"
        for q in (None, 1):
            self.snap["local"]["queue"] = q
            self.assertFalse(self.team("plan", doc=raw)["plans"]["tests"]["local_blocks"])
        raw["blocks"][1]["local_only"] = True
        self.assertEqual(self.team("plan", doc=raw)["plans"]["tests"]["local_blocks"], ["suite"])

    def test_confirmed_defects_reduce_quality_without_becoming_training_times(self):
        rows = [
            (
                dict(plan=dict(signature="shared", duration_s=10), revision=1),
                dict(
                    status=state,
                    comparable=state == "accepted",
                    first_pass=state == "accepted",
                    wall_s=wall,
                ),
            )
            for state, wall in [("accepted", 10), ("accepted", 20), ("defect", 1)]
        ]
        with patch("team_history.completed", return_value=rows):
            history = team_history.prior(self.db, 45)["shared"]
        self.assertEqual(history["n"], 2)
        self.assertEqual(history["quality_n"], 3)
        self.assertEqual(history["first_pass_pct"], 66.7)
        self.assertEqual(history["median_ratio"], 1.5)
        self.assertTrue(team_policy.unreliable(dict(history=history)))
        self.assertFalse(team_policy.mature(dict(history=history)))
