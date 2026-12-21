"""Decision support must be reproducible without account access or invoking Orca."""

import json
from unittest.mock import patch
from tests.test_analytics import State
from tests.test_recommend_policy import make_snap, make_window
import experience
import orchestrator
from recommendation import recommend


class Advice(State):
    def setUp(self):
        super().setUp()
        self.snap = make_snap()

    def advise(self, kind="implementation", **options):
        return recommend(self.conf, self.snap, kind=kind, **options)

    def test_measured_queue_only_astra_accepted(self):
        result = self.advise("queue", urgent=True)
        self.assertEqual(result["recommended"], "codex")
        self.assertIn("numeric_roundtrip", result["checks"])
        candidates = {r["agent"]: r for r in result["candidates"]}
        for agent, r in candidates.items():
            self.assertEqual(r["evidence"]["accepted"], agent == "codex")
            self.assertEqual(r["evidence"]["passed"], 14)
        self.assertEqual(
            candidates["codex"]["dispatch_args"],
            ["--agent", "codex", "--model", "gpt-6.3-astra", "--effort", "medium"],
        )
        self.assertEqual(candidates["opencode2"]["dispatch_args"], ["--agent", "opencode2"])

    def test_background_tests_and_urgency(self):
        result = self.advise("tests", independent=True)
        self.assertEqual(result["recommended"], "opencode2")
        self.assertEqual(result["candidates"][0]["evidence"]["passed"], 23)
        self.assertNotIn("s", result["candidates"][0]["evidence"])
        self.assertEqual(self.advise("tests", urgent=True)["recommended"], "codex")
        self.snap["local"]["queue"] = 2
        self.assertNotEqual(self.advise("tests", independent=True)["recommended"], "opencode2")

    def test_pool_scope_and_conditional_use(self):
        result = self.advise("inbox", independent=True, external_check=True)
        self.assertEqual(result["recommended"], "cursor")
        self.assertIn("independent_regression", result["checks"])
        self.assertNotEqual(self.advise("inbox", independent=True)["recommended"], "cursor")
        self.snap["limits"]["cursor"]["windows"] = {"monthly": make_window()}
        self.assertNotIn("cursor", [c["agent"] for c in self.advise()["candidates"]])

    def test_no_comparing_different_prompt_sizes(self):
        for opts in ({}, {"input_bytes": 849290}, {"context_tokens": 780000}):
            result = self.advise("context", **opts)
            self.assertEqual(result["recommended"], "kimi")
            row = result["candidates"][0]
            self.assertEqual(row["dispatch_args"], ["--agent", "kimi"])
            self.assertEqual(row["evidence"]["n"], 2)
            self.assertEqual(row["evidence"]["passed"], 16)
            self.assertIn("quota_multiplier:2x", row["warnings"])
        self.assertEqual(
            self.advise("context", input_bytes=195485, urgent=True)["recommended"], "codex"
        )

    def test_kimi_missing_or_exhausted_window_never_selected(self):
        for k in ("session", "monthly"):
            for missing in (True, False):
                self.snap = make_snap()
                w = self.snap["limits"]["kimi"]["windows"]
                if missing:
                    del w[k]
                else:
                    w[k]["left_pct"] = 0
                result = self.advise("context", input_bytes=849290)
                self.assertEqual(result["recommended"], "opencode2")

    def test_local_lock_cannot_be_relaxed_by_recommendation(self):
        self.conf.update(local_only=True, allow_metered=True, allow_unverified=True)
        self.snap["local"]["cli"] = False
        self.assertFalse(self.advise("review", urgent=True)["candidates"])

    def test_do_not_borrow_other_profiles(self):
        self.conf["routes"]["opencode2"]["configured"] = "other"
        self.snap["models"]["codex"][0]["efforts"] = ["high"]
        result = self.advise("tests", independent=True)
        self.assertEqual({r["agent"] for r in result["excluded"]}, {"opencode2", "codex"})

    def test_history_needs_matching_work_and_a_minimum_sample(self):
        item = dict(
            agent="opencode2",
            model=self.conf["routes"]["opencode2"]["configured"],
            provider="litellm",
            kind="tests",
            effort="default",
            proof="verified",
            backend="orca",
            mode="child",
            last=1,
            language="python",
            complexity="bounded",
            first_pass_pct=0,
            accepted_pct=0,
            n=3,
            median={"elapsed_s": 1},
        )

        def winner(**changes):
            return self.advise(
                "tests", language="python", independent=True, history=[dict(item, **changes)]
            )["recommended"]

        self.assertNotEqual(winner(), "opencode2")
        for k, v in (
            ("n", 2),
            ("kind", "calibration"),
            ("effort", "high"),
            ("mode", "isolated"),
            ("backend", "isolated"),
            ("language", "go"),
            ("account", "another"),
            ("proof", "mismatch"),
            ("complexity", "hard"),
        ):
            self.assertEqual(winner(**{k: v}), "opencode2", k)

    def test_capacity_and_reserve(self):
        self.snap["workload"]["reserved"] = [{"agent": "opencode2"}] * self.conf["max_local"]
        self.assertNotIn("opencode2", [r["agent"] for r in self.advise("tests")["candidates"]])
        self.snap["limits"]["codex"]["windows"]["weekly"].update(left_pct=6, risk="reserve")
        self.assertEqual(self.advise("browser")["recommended"], "kimi")
        self.assertEqual(self.advise("browser", urgent=True)["recommended"], "codex")

    def test_keep_trivial_and_architecture_local_to_coordinator(self):
        for req in (dict(complexity="trivial"), dict(kind="architecture")):
            self.assertEqual(self.advise(**req)["strategy"], "coordinator")
            self.assertIsNone(self.advise(**req)["recommended"])

    def test_different_kinds_have_independent_strategy_evidence(self):
        study = self.advise("greenfield")["strategy_evidence"]
        self.assertEqual((study["solo_n"], study["pair_n"]), (3, 3))
        self.assertEqual((study["solo_s"], study["pair_s"]), (97.46, 97.655))
        nav = self.advise("navigation")["strategy_evidence"]
        self.assertEqual((nav["direct_s"], nav["with_draft_s"]), (65.195, 109.868))
        self.assertEqual((nav["repair_extra_passed"], nav["repair_extra_total"]), (1, 4))
        self.assertFalse(self.advise("queue")["strategy_evidence"])

    def test_default_reference_and_out_of_range(self):
        result = self.advise("context")
        self.assertEqual(result["reference_bytes"], 849376)
        self.assertIn("largest_common_reference", result["reasons"])
        codex = next(c for c in result["candidates"] if c["agent"] == "codex")
        self.assertIn("beyond_measured_input", codex["warnings"])
        self.assertIn("different_measured_size", codex["warnings"])
        result = self.advise("context", input_bytes=1400000)
        self.assertIsNone(result["recommended"])
        self.assertEqual(result["strategy"], "review_before_delegation")
        for bad in (True, -1, 1.0, "1"):
            with self.assertRaises(ValueError):
                self.advise("context", input_bytes=bad)

    def test_cursor_only_for_external_check_on_independent_work(self):
        self.conf["excluded_agents"] = ["codex", "opencode2", "kimi"]
        for independent, external in ((True, False), (False, True), (False, False)):
            self.assertIsNone(
                self.advise("inbox", independent=independent, external_check=external)["recommended"]
            )
        self.assertEqual(
            self.advise("inbox", independent=True, external_check=True)["recommended"], "cursor"
        )

    def test_urgency_does_not_bypass_exhaustion(self):
        week = self.snap["limits"]["codex"]["windows"]["weekly"]
        week.update(risk="fast", left_pct=26)
        self.assertEqual(self.advise(urgent=True)["recommended"], "codex")
        week.update(left_pct=0)
        self.assertNotIn("codex", [r["agent"] for r in self.advise(urgent=True)["candidates"]])

    def test_two_window_budget_and_pressure_change_the_routing(self):
        def pick():
            return self.advise("corpus", independent=True, external_check=True)["recommended"]

        windows = self.snap["limits"]["kimi"]["windows"]
        windows["session"].update(budget_per_day=200)
        windows["monthly"].update(budget_per_day=3)
        self.snap["limits"]["cursor"]["windows"]["Cursor Models"].update(budget_per_day=17)
        self.assertEqual(pick(), "cursor")
        windows["monthly"].update(budget_per_day=22)
        self.assertEqual(pick(), "kimi")
        windows["session"]["risk"] = "fast"
        self.assertEqual(pick(), "cursor")
        self.snap["workload"]["workspace_live"] = {"cursor": 2}
        windows["session"]["risk"] = "safe"
        self.assertNotEqual(pick(), "cursor")

    def test_no_raw_error_in_unavailable_route(self):
        self.snap["limits"]["kimi"].update(
            status="error", issue="kimi_session_expired", error="PRIVATE"
        )
        result = self.advise("context")
        reason = next(e for e in result["excluded"] if e["agent"] == "kimi")
        self.assertEqual(reason["issue"], "kimi_session_expired")
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_project_time_only_when_all_modes_and_samples_match(self):
        self.conf["excluded_agents"] = ["opencode2", "cursor"]

        def sample(row):
            return dict(
                agent=row["agent"],
                model=row["model"],
                kind="browser",
                mode="child",
                backend="orca",
                provider=row["agent"],
                proof=row["proof"],
                n=4,
                last=1,
                effort=row["effort"],
                language="mixed",
                complexity="bounded",
                accepted_pct=100,
                first_pass_pct=100,
                median={"elapsed_s": 2 if row["agent"] == "kimi" else 10},
            )

        history = [sample(c) for c in self.advise("browser")["candidates"]]
        fast = self.advise("browser", history=history)
        self.assertEqual(fast["recommended"], "kimi")
        self.assertIn("project_medians", fast["reasons"])
        history[0]["mode"] = "worker"
        self.assertEqual(self.advise("browser", history=history)["recommended"], "codex")

    def test_cli_does_not_launch_or_leak_snapshots(self):
        self.snap["limits"]["cursor"]["account"] = "NOT_FOR_PROPOSALS"
        for cmd in ("recommend", "status"):
            args = orchestrator.parser().parse_args(
                [cmd, "--kind", "tests", "--independent", "--language", "python"]
            )
            with (
                patch("discovery.discover", return_value=make_snap() if cmd == "status" else self.snap),
                patch("dispatch.start") as start,
            ):
                info = orchestrator.run(args, self.db, self.conf, [])
            rec = info["advice"] if cmd == "status" else info
            self.assertEqual(rec["recommended"], "opencode2")
            self.assertNotIn("NOT_FOR_PROPOSALS", json.dumps(rec))
            start.assert_not_called()
            self.assertFalse(experience.running(self.db))
