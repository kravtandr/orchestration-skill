"""Offline replay of planning decisions, separate from actual developer measurements."""

import copy
import json
from unittest.mock import patch

from tests.test_team_flow import TeamFixture, block, workload
from tools import sync_site

import experience
import settings
import team_history
import team_plan


def parts(**kwargs):
    return workload(
        block("logic", 80, targets=["new/logic.py"]),
        block("suite", 45, role="tests", targets=["new/test.py"]),
        **kwargs,
    )


def author(**kwargs):
    return workload(
        block("author", 85, via="child", agent="codex", targets=["new/logic.py", "new/test.py"]),
        **kwargs,
    )


class Delivery(TeamFixture):
    def setUp(self):
        super().setUp()
        check = patch("team_plan.child_available", return_value=True)
        self.clean = check.start()
        self.addCleanup(check.stop)

    def compare(self, split, other):
        path = self.manifest.with_name("one-private.json")
        path.write_text(json.dumps(other))
        return self.team("plan", "--single-file", str(path), doc=split)

    def test_installable_observations_are_frozen_separately(self):
        study = sync_site.comparison_summary(sync_site.parallelism())
        self.assertEqual(settings.parallelism(), study)
        self.assertEqual(study["n_per_plan"], 1)
        self.assertEqual(
            study["wall_s"], dict(solo=101.395, adaptive=210.865, four=539.231, serial=431.621)
        )
        self.assertEqual(study["caught_markdown"], 0)
        self.assertEqual(study["caught_timing"], 2)
        self.assertEqual(study["qwen_tests"]["interruptions"], 1)
        for name in ("usage", "files", "account", "prompt", "metrics", "taskId", "dispatch"):
            self.assertNotIn('"' + name + '":', json.dumps(study))
        response = self.call("recommend", "--kind", "command-line")
        self.assertEqual(response["strategy_evidence"], study)
        self.assertEqual(response["recommended"], "codex")
        self.assertIn("raw_vs_computed_precision", response["checks"])
        self.assertEqual(
            self.call("recommend", "--kind", "tests")["test_evidence"], study["qwen_tests"]
        )
        self.assertFalse(experience.running(self.db))

    def test_cli_and_status_can_express_speed_and_quota_without_bypassing_admission(self):
        self.snap["limits"]["codex"]["windows"]["weekly"]["risk"] = "fast"
        self.assertEqual(
            self.call("status", "--priority", "speed")["advice"]["recommended"], "codex"
        )
        for key, expected in (
            ("speed", "codex"),
            ("quota", "opencode2"),
            ("balanced", "opencode2"),
        ):
            rec = self.call("recommend", "--kind", "tests", "--independent", "--priority", key)
            self.assertEqual(rec["priority"], key)
            self.assertEqual(rec["recommended"], expected)
        self.snap["limits"]["codex"]["windows"]["weekly"]["left_pct"] = 0
        for key in ("balanced", "speed", "quota"):
            offer = self.call("recommend", "--kind", "cli", "--priority", key, "--urgent")
            self.assertNotIn("codex", {r["agent"] for r in offer["candidates"]})
            self.assertEqual(offer["priority"], "speed")
            local = self.call("recommend", "--kind", "cli", "--priority", key, "--local-only")
            self.assertEqual([r["agent"] for r in local["candidates"]], ["opencode2"])
        self.assertFalse(experience.running(self.db))

    def test_validation_and_legacy_shape(self):
        raw = parts()
        doc, _ = team_plan.normalize(raw)
        for key in ("solo_s", "coupling", "priority", "guard_count"):
            self.assertNotIn(key, doc)
        for key, invalid in (
            ("solo_s", (True, 0, -1, float("inf"), float("nan"), None, "15", 10**12 + 1)),
            ("priority", ("turbo", 3, {}, None)),
            ("coupling", ("tight", [], True)),
            ("guard_count", (-1, 1.5, False, "2")),
        ):
            for value in invalid:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    team_plan.normalize(dict(raw, **{key: value}))

    def test_rough_split_winner_and_conservative_recommendation_are_distinct(self):
        raw = parts()
        p = self.team("plan", doc=raw)
        self.assertEqual(p["recommended"], "solo")
        self.assertNotEqual(p["decision"]["fastest"], "solo")
        self.assertEqual(p["decision"]["reason"], "shared_without_baseline")
        self.assertEqual(p["decision"]["coupling_source"], "code_and_tests")
        self.assertEqual(p["plans"]["solo"]["expected_s"], 135)
        self.assertIn("known_fault", p["plans"]["solo"]["checks"])
        self.assertIn("integrated_run", p["plans"]["solo"]["checks"])
        self.assertEqual(self.team("plan", doc=dict(raw, priority="speed"))["recommended"], "solo")
        for change in (
            dict(coupling="independent"),
            dict(complexity="large"),
        ):
            self.assertNotEqual(self.team("plan", doc=dict(raw, **change))["recommended"], "solo")
        forced = self.team("start", "--strategy", "tests", doc=raw)
        self.assertEqual(forced["strategy"], "tests")
        self.assertEqual(forced["recommended"], "solo")
        self.assertFalse(experience.running(self.db))

    def test_shared_inputs_signal_and_override(self):
        raw = workload(
            *(block(k, 100, inputs=["shared.py"], targets=[k + ".py"]) for k in ("left", "right"))
        )
        self.assertEqual(self.team("plan", doc=raw)["decision"]["coupling_source"], "shared_inputs")
        self.assertEqual(self.team("plan", doc=raw)["recommended"], "solo")
        raw["coupling"] = "independent"
        self.assertEqual(self.team("plan", doc=raw)["decision"]["reason"], "cold_start_margin")
        for block_spec in raw["blocks"]:
            block_spec["seconds"] = 300
        self.assertEqual(self.team("plan", doc=raw)["recommended"], "parallel")

    def test_whole_forecast_preserves_dag_and_has_a_distinct_history(self):
        raw = parts(solo_s=70)
        raw["blocks"][1]["after"] = ["logic"]
        p = self.team("plan", doc=raw)["plans"]["solo"]
        self.assertEqual(p["basis"], "whole")
        self.assertEqual(p["duration_s"], 80)
        self.assertEqual(p["host_work_s"], 70)
        self.assertEqual(p["critical_path"], ["logic", "suite", "verify:all"])
        self.assertEqual(p["timeline"][1]["end_s"], 70)
        self.assertNotEqual(
            p["signature"], self.team("plan", doc=parts())["plans"]["solo"]["signature"]
        )
        raw.pop("solo_s")
        self.assertNotEqual(
            p["signature"], self.team("plan", doc=raw)["plans"]["solo"]["signature"]
        )

    def test_indifference_band_is_one_handoff_not_a_modified_estimate(self):
        raw = parts()
        result = self.team("plan", doc=raw)
        best = result["decision"]["fastest"]
        expected = result["plans"][best]["expected_s"]
        raw["solo_s"] = expected + 12 - raw["verify_s"]
        close = self.team("plan", doc=raw)
        self.assertEqual(close["plans"][best]["expected_s"], expected)
        self.assertEqual(close["decision"]["reason"], "within_one_handoff")
        self.assertEqual(close["decision"]["margin_s"], 12)
        raw["solo_s"] += 1
        self.assertNotEqual(self.team("plan", doc=raw)["recommended"], "solo")

    def test_quota_mode_protects_host_deadline_urgent_takes_precedence(self):
        plan = self.team("plan", doc=parts(priority="quota", solo_s=1))
        winner = plan["plans"][plan["recommended"]]
        self.assertEqual(winner["host_work_s"], 1)
        self.assertEqual(plan["recommended"], "solo")
        self.assertEqual(plan["decision"]["gain_s"], 0)
        urgent = self.team("plan", doc=parts(priority="quota", urgent=True, solo_s=1))
        self.assertEqual(urgent["decision"]["priority"], "speed")
        self.assertEqual(urgent["recommended"], "solo")

    def test_auto_does_not_overrule_repeated_comparable_evidence(self):
        raw = parts()
        # Only the tests may move. Both ways of proposing that assignment
        # must use its evidence, without introducing a third, untried team.
        raw["blocks"][0]["via"] = "coordinator"
        doc, private = team_plan.normalize(raw)
        p = team_plan.compare(doc, private, self.conf, self.snap)
        history = {
            x["signature"]: dict(n=3, median_ratio=1, first_pass_pct=100)
            for x in p["plans"].values()
            if x["eligible"]
        }
        q = team_plan.compare(doc, private, self.conf, self.snap, prior=history)
        self.assertNotEqual(q["recommended"], "solo")
        for key, row in history.items():
            if key != p["plans"]["solo"]["signature"]:
                row["first_pass_pct"] = 66.7
        q = team_plan.compare(doc, private, self.conf, self.snap, prior=history)
        self.assertEqual(q["recommended"], "solo")
        self.assertEqual(q["decision"]["reason"], "first_pass_history")

    def test_critical_local_tie_vs_short_parallel_background(self):
        raw = parts(coupling="independent")
        raw["blocks"][0]["via"] = "coordinator"
        quick = self.team("plan", doc=raw)["plans"]["tests"]
        self.assertEqual(quick["assignment"]["suite"]["agent"], "opencode2")
        raw["blocks"][1]["seconds"] = 100
        tied = self.team("plan", doc=raw)["plans"]["tests"]
        self.assertNotEqual(tied["assignment"]["suite"]["agent"], "opencode2")
        self.assertFalse(tied["local_tests_on_path"])
        for change in (
            dict(agent="opencode2"),
            dict(local_only=True),
            dict(estimates_s={"opencode2": 90}),
        ):
            other = copy.deepcopy(raw)
            other["blocks"][1].update(change)
            guarded = self.team("plan", doc=other)["plans"]["tests"]
            self.assertEqual(guarded["assignment"]["suite"]["agent"], "opencode2")
            self.assertEqual(guarded["local_tests_on_path"], ["suite"])
        raw["priority"] = "quota"
        self.assertFalse(self.team("plan", doc=raw)["plans"]["tests"]["local_tests_on_path"])

    def test_critical_tie_keeps_local_when_comparable_project_results_are_better(self):
        raw = parts(coupling="independent")
        raw["blocks"][0]["via"] = "coordinator"
        raw["blocks"][1]["seconds"] = 100
        doc, private = team_plan.normalize(raw)
        self.conf["excluded_agents"] = ["cursor", "kimi"]
        rows = []
        for item in self.call("recommend", "--kind", "tests", "--language", "python")["candidates"]:
            agent = item["agent"]
            rows.append(
                dict(
                    agent=agent,
                    model=item["model"],
                    effort=item["effort"],
                    provider=self.conf["routes"][agent]["provider"],
                    n=3,
                    last=1,
                    proof="verified",
                    backend="orca",
                    mode="child",
                    kind="tests",
                    language="python",
                    complexity="bounded",
                    first_pass_pct=100,
                    accepted_pct=100,
                    median={"elapsed_s": 45 if agent == "opencode2" else 70},
                )
            )

        def forecast():
            return team_plan.compare(doc, private, self.conf, self.snap, history=rows)["plans"][
                "tests"
            ]

        favored = forecast()
        self.assertEqual(favored["assignment"]["suite"]["agent"], "opencode2")
        self.assertEqual(favored["duration_s"], 122)
        local = next(row for row in rows if row["agent"] == "opencode2")
        local["first_pass_pct"] = 66.7
        self.assertEqual(forecast()["assignment"]["suite"]["agent"], "codex")
        local.update(n=2, first_pass_pct=100)
        self.assertEqual(forecast()["assignment"]["suite"]["agent"], "codex")

    def test_tests_waiting_just_before_a_critical_transfer_are_not_background_work(self):
        raw = parts(coupling="independent")
        raw["blocks"][0]["via"] = "coordinator"
        # Host finishes at 80. Test report at 68 leaves exactly one handoff before transfer.
        raw["blocks"][1]["seconds"] = 63
        plan = self.team("plan", doc=raw)["plans"]["tests"]
        self.assertIn("merge:suite", plan["critical_path"])
        self.assertNotIn("suite", plan["critical_path"])
        self.assertEqual(plan["test_buffer_s"], {"suite": 12})
        self.assertNotEqual(plan["assignment"]["suite"]["agent"], "opencode2")
        self.assertEqual(plan["expected_s"], 97)
        tid = self.start(raw, "--strategy", "tests")
        self.assertNotIn("suite", self.team("next", tid)["reconsider"])
        raw["blocks"][1]["seconds"] -= 1
        later = self.team("plan", doc=raw)["plans"]["tests"]
        self.assertEqual(later["test_buffer_s"]["suite"], 13)
        self.assertEqual(later["assignment"]["suite"]["agent"], "opencode2")
        self.assertEqual(later["expected_s"], 97)

    def test_guard_coverage_and_coupling_define_separate_history_groups(self):
        def signature(**edits):
            return self.team("plan", doc=parts(**edits))["plans"]["solo"]["signature"]

        self.assertEqual(signature(), signature(coupling="shared"))
        self.assertNotEqual(signature(), signature(coupling="independent"))
        self.assertNotEqual(signature(), signature(guard_count=1))

    def test_accepted_blocks_and_pinned_routes_keep_their_own_checks(self):
        raw = parts(kind="cli", external_check=True)
        raw["blocks"][0].update(agent="cursor", kind="browser")
        pinned = self.team("plan", doc=raw)["plans"]["parallel"]
        self.assertIn("independent_regression", pinned["assignment"]["logic"]["checks"])
        self.assertIn("independent_regression", pinned["checks"])
        self.assertIn("keyboard_focus", pinned["checks"])
        self.assertIn("raw_vs_computed_precision", pinned["checks"])
        self.assertEqual(pinned["checks"].count("integrated_run"), 1)
        raw["blocks"][0].pop("agent")
        raw["blocks"][0]["via"] = "coordinator"
        team = self.start(raw)
        job = self.team("launch", team, "--only", "logic", doc=raw)["results"]["logic"]["job"]
        self.team("done", team, job, "--outcome", "accepted")
        updated = self.team("replan", team, doc=raw)
        self.assertIn("keyboard_focus", updated["plan"]["checks"])
        self.assertIn("keyboard_focus", self.team("next", team)["checks"])

    def test_history_ranks_variants_before_selecting_a_parallel_plan(self):
        raw = parts(coupling="independent")
        doc, private = team_plan.normalize(raw)
        original = team_plan.compare(doc, private, self.conf, self.snap)["plans"]["parallel"]
        self.assertEqual(original["assignment"]["logic"]["via"], "coordinator")
        history = {original["signature"]: dict(n=3, median_ratio=2.5, first_pass_pct=100)}
        revised = team_plan.compare(doc, private, self.conf, self.snap, prior=history)
        best = revised["plans"]["parallel"]
        self.assertNotEqual(best["signature"], original["signature"])
        # The host can now keep the implementation and change only the slow tester.
        self.assertEqual(best["assignment"]["logic"]["via"], "coordinator")
        self.assertNotEqual(best["assignment"]["suite"]["agent"], original["assignment"]["suite"]["agent"])
        self.assertLess(best["expected_s"], original["duration_s"] * 2.5)
        self.assertEqual(best["duration_s"], original["duration_s"])
        self.assertEqual(best["source"], "estimates")

    def test_replan_estimates_only_remaining_blocks_and_preserves_checks(self):
        raw = parts(solo_s=60, guard_count=1)
        team = self.start(raw)
        receipt = self.team("launch", team, doc=raw)["results"]["logic"]
        status = self.team("next", team)
        self.assertEqual(status["active"]["logic"]["planned_s"], 38.4)
        self.assertEqual(status["guard_count"], 1)
        self.team("done", team, receipt["job"], "--outcome", "accepted")
        with self.assertRaisesRegex(ValueError, "Cannot drop"):
            self.team("replan", team, doc=dict(raw, guard_count=0))
        after = self.team("replan", team, doc=raw)
        self.assertEqual(after["plan"]["basis"], "blocks")
        self.assertEqual(after["plan"]["duration_s"], 55)
        self.assertEqual(after["scope"], "pending_only")

    def test_single_author_comparison_checks_paths_not_prompts_and_never_launches(self):
        data = self.compare(parts(), author())
        self.assertEqual(data["recommended"], "solo")
        alt = data["comparison"]
        self.assertNotEqual(alt["file_strategy"], "solo")
        self.assertEqual(alt["single_strategy"], "parallel")
        self.assertEqual(alt["single"]["expected_s"], 107)
        self.assertEqual(alt["decision"]["baseline"], "single_child")
        self.assertEqual(alt["decision"]["recommended"], "single")
        self.assertFalse(alt["launched"])
        self.assertNotIn("Do not persist", json.dumps(data))
        self.assertNotIn("new/logic.py", json.dumps(data))
        self.assertFalse(team_history.open_runs(self.db))
        with patch("team_plan.child_available", side_effect=lambda f: len(f["targets"]) == 1):
            blocked = self.compare(parts(), author())["comparison"]
        self.assertFalse(blocked["single"]["eligible"])
        self.assertIsNone(blocked["delta_vs_single_s"])
        self.assertEqual(blocked["decision"]["recommended"], "file")

    def test_team_stats_separate_one_child_from_parallel_under_the_same_strategy(self):
        for doc in (author(), parts()):
            tid = self.start(doc, "--strategy", "parallel")
            self.team("abort", tid)
            self.assertEqual(self.team("stats", tid)["single_child"], len(doc["blocks"]) == 1)
        groups = self.team("stats")
        self.assertEqual(len(groups), 2)
        self.assertEqual({g["single_child"] for g in groups}, {True, False})
        self.assertEqual({g["strategy"] for g in groups}, {"parallel"})
        for group in groups:
            self.assertEqual(group["forecast_n"], 0)
            self.assertIsNone(group["median_abs_error_s"])

    def test_forecast_errors_do_not_cancel_and_missing_is_not_zero(self):
        doc, _ = team_plan.normalize(parts())
        sample = (
            {"doc": doc, "strategy": "parallel", "revision": 1},
            dict(status="accepted", wall_s=15, first_pass=True, single_child=False, peak=2),
        )
        rows = [
            (sample[0], dict(sample[1], id=k, estimate_error_s=error))
            for k, error in enumerate((None, -3, 5, 0))
        ]
        with patch("team_history.completed", return_value=rows):
            (group,) = self.team("stats")
        self.assertEqual(group["forecast_n"], 3)
        self.assertEqual(group["median_abs_error_s"], 3)

    def test_sequential_children_have_their_own_forecast_history(self):
        runs = json.loads((sync_site.ROOT / "study/parallelism/results.json").read_text())["runs"]
        doc, _ = team_plan.normalize(parts())
        rows = []
        for label, r in runs.items():
            metrics = dict(
                id=label,
                first_pass=r["first_pass"],
                status=r["status"],
                single_child=len(r["timeline"]) == 1,
                peak=r["peak"],
                wall_s=r["wall_s"],
                estimate_error_s=round(r["wall_s"] - r["expected_s"], 3),
            )
            rows.append((dict(doc=doc, strategy="parallel", revision=1), metrics))
        with patch("team_history.completed", return_value=rows):
            groups = {(g["single_child"], g["overlapped"]): g for g in self.team("stats")}
        self.assertEqual(groups[True, False]["runs"], ["solo"])
        self.assertEqual(groups[False, False]["runs"], ["serial"])
        self.assertEqual(set(groups[False, True]["runs"]), {"adaptive", "four"})
        self.assertEqual(groups[False, True]["forecast_n"], 2)
        self.assertEqual(groups[False, True]["median_abs_error_s"], 242.048)

    def test_alternatives_do_not_drop_requirements_or_expand_data_access(self):
        for changes in (
            {"via": "native"},
            {"via": "auto"},
            {"targets": ["new/test.py"]},
            {"inputs": ["another.py"]},
            {"targets": ["new/test.py", "new/logic.py", "third.py"]},
        ):
            one = author()
            one["blocks"][0].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.compare(parts(), one)
        for edits in (
            {"agent": "kimi"},
            {"via": "coordinator"},
            {"after": ["logic"]},
            {"kind": "integration"},
            {"context_tokens": 9000},
            {"local_only": True},
        ):
            two = parts()
            two["blocks"][1].update(edits)
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                self.compare(two, author())
        for opts in ({"verify_s": 100}, {"guard_count": 2}, {"priority": "speed"}):
            with self.assertRaises(ValueError):
                self.compare(parts(**opts), author())

    def test_replay_actual_cli_estimates_does_not_treat_one_run_as_calibration(self):
        data = json.loads((sync_site.ROOT / "study/parallelism/results.json").read_text())
        inputs = data["runs"]["adaptive"]["plan"]
        common = {k: inputs[k] for k in ("startup_s", "integration_s", "verify_s")}
        common.update(kind="cli", external_check=True)
        split = workload(
            *(
                block(
                    k,
                    **v,
                    role="tests" if k == "tests" else "work",
                    via="child",
                    targets=[k + ".py"],
                )
                for k, v in inputs["blocks"].items()
            ),
            **common,
        )
        single = workload(
            block(
                "whole",
                **data["runs"]["solo"]["plan"]["blocks"]["single"],
                via="child",
                targets=[k + ".py" for k in inputs["blocks"]],
            ),
            **common,
        )
        replay = self.compare(split, single)
        pair = replay["comparison"]
        self.assertEqual(replay["decision"]["coupling_source"], "bounded_cli")
        self.assertEqual(replay["field"]["contracts"], 1)
        self.assertEqual(pair["single"]["expected_s"], 327)
        self.assertEqual(replay["plans"]["parallel"]["expected_s"], 133)
        self.assertEqual(replay["plans"]["parallel"]["test_buffer_s"], {"tests": 1})
        self.assertNotEqual(
            replay["plans"]["parallel"]["assignment"]["tests"]["agent"], "opencode2"
        )
        self.assertFalse(replay["plans"]["solo"]["eligible"])
        self.assertIsNone(pair["single"]["history"])
        self.assertEqual(pair["decision"]["fastest"], "file")
        self.assertEqual(pair["decision"]["recommended"], "single")
        self.assertEqual(pair["delta_vs_single_s"], 194)
        for manifest in (split, single):
            manifest.update(priority="speed")
        self.assertEqual(
            self.compare(split, single)["comparison"]["decision"]["recommended"], "single"
        )
        for manifest in (split, single):
            manifest.update(coupling="independent")
        self.assertEqual(
            self.compare(split, single)["comparison"]["decision"]["recommended"], "file"
        )
        for manifest in (split, single):
            manifest.update(priority="quota", coupling="shared")
        self.assertEqual(
            self.compare(split, single)["comparison"]["decision"]["recommended"], "single"
        )
