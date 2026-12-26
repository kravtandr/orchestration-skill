"""Offline decision replay. The timings below are the original estimates, not new observations."""

import json
from unittest import TestCase
from unittest.mock import patch

from tests.test_team_flow import TeamFixture, block, workload
from tools import outcome_study

import dispatch
import recommendation
import settings
import team_history

# Public structural inputs from the crossover, with neutral paths, IDs and briefs.
SHAPES = {
    "usage": ("cli", "python", 104, [75, 47]),
    "widgets": ("implementation", "javascript", 204, [77, 75, 83]),
    "sql": ("implementation", "sql", 130, [60, 66, 67]),
    "tests": ("tests", "python", 174, [71, 84, 85]),
}


def manifests(case="sql", **options):
    kind, lang, total, sizes = SHAPES[case]
    common = dict(
        kind=kind,
        language=lang,
        priority="balanced",
        external_check=True,
        guard_count=1,
        coupling="auto" if case == "usage" else "independent",
        startup_s=7,
        integration_s=6,
        verify_s=4,
    )
    common.update(options)
    targets = [f"output/part{i}" for i in range(len(sizes))]
    inputs = [f"src/entry{i}" for i in range(len(sizes))] if case == "tests" else []
    split = workload(
        *(
            block(
                f"part{i}",
                size,
                via="child",
                targets=[targets[i]],
                inputs=inputs[i : i + 1],
                role="tests" if case == "tests" else "work",
            )
            for i, size in enumerate(sizes)
        ),
        **common,
    )
    single = workload(block("whole", total, via="child", targets=targets, inputs=inputs), **common)
    return split, single


def observation(n=3, first=100, median=1, p80=1):
    return dict(n=n, first_pass_pct=first, median_ratio=median, p80_ratio=p80)


class Data(TestCase):
    def test_separate_pairs_and_controls(self):
        study = outcome_study.summary()
        self.assertEqual(settings.outcomes(), study)
        self.assertEqual(
            [study[k] for k in ("pairs", "codex_faster", "codex_before_reports")], [8, 8, 8]
        )
        self.assertEqual(study["total_s"], dict(codex=517.915, balanced=904.931))
        self.assertEqual(study["extra_pct"], 74.7)
        self.assertEqual(study["assignments"], dict(cursor=6, kimi=8, opencode2=6))
        self.assertEqual(study["profiles"]["cursor"]["proof"], "launch")
        cases = study["cases"]
        self.assertEqual(cases["usage"]["balanced"]["first"], [31, 31])
        self.assertEqual(cases["usage"]["balanced"]["python312_first"], [32, 32])
        self.assertEqual(cases["widgets"]["balanced"]["first"], [37, 37])
        self.assertEqual(cases["widgets"]["balanced"]["final"], [38, 38])
        self.assertEqual(cases["tests"]["unit"], "mutants")
        self.assertEqual(cases["tests"]["codex"]["first"], [36, 35])
        self.assertEqual(cases["tests"]["balanced"]["first"], [31, 31])
        self.assertEqual(cases["sql"]["control"]["first"], [36])
        self.assertNotIn("control", cases["usage"])
        self.assertEqual(sum("control" in c for c in cases.values()), study["controls"])

    def test_snapshot_rejects_missing_cases_private_data_and_bad_types(self):
        original = json.loads(outcome_study.SNAPSHOT.read_text())
        for key, value in (
            ("agents", ["unmeasured"]),
            ("wall_s", False),
            ("wall_s", float("nan")),
            ("wall_s", 1),
            ("corrected", 0),
            ("first", 45),
            ("first", True),
            ("final", 0),
            ("dispatch", "secret"),
            ("prompt", "secret"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                outcome_study.summary({**original, "sql-a1": {**original["sql-a1"], key: value}})
        del original["usage-b2"]
        with self.assertRaises(ValueError):
            outcome_study.summary(original)

    def test_original_tests_are_required_but_do_not_inflate_mutation_score(self):
        scores = {f"m/mutant/{i}": True for i in range(36)}
        scores.update({f"{i}/original": True for i in range(3)})
        result = dict(results=scores, passed=39, total=39)
        self.assertEqual(outcome_study.points(result, "tests"), 36)
        scores["1/original"] = False
        with self.assertRaisesRegex(ValueError, "baseline"):
            outcome_study.points(dict(result, passed=38), "tests")


class Decisions(TeamFixture):
    def setUp(self):
        super().setUp()
        stub = patch("team_plan.child_available", return_value=True)
        stub.start()
        self.addCleanup(stub.stop)
        self.one = self.manifest.with_name("whole.json")
        self.option = ("--single-file", str(self.one))
        self.week = self.snap["limits"]["codex"]["windows"]["weekly"]

    def compare(self, split, single, action="plan"):
        self.one.write_text(json.dumps(single))
        return self.team(action, *self.option, doc=split)

    def test_replay_preparation_estimates_even_in_soft_reserve(self):
        for case in SHAPES:
            for priority in ("balanced", "speed"):
                for left in (80, 1):
                    with self.subTest(case=case, priority=priority, left=left):
                        self.week["left_pct"] = left
                        result = self.compare(*manifests(case, priority=priority))
                        pair = result["comparison"]
                        self.assertEqual(
                            result["selection"], dict(manifest="single", strategy="parallel")
                        )
                        self.assertTrue(pair["decision"]["short"])
                        self.assertEqual(pair["decision"]["fastest"], "file")
                        self.assertEqual(pair["decision"]["whole_work_s"], SHAPES[case][2])
                        self.assertGreater(pair["delta_vs_single_s"], 0)
                        self.assertEqual(pair["single"]["assignment"]["whole"]["agent"], "codex")
                        self.assertIn("codex", pair["authors"])
                        self.assertGreater(len(pair["authors"]), 1)
                        self.assertEqual(result["paired_evidence"]["case"], case)
                        self.assertNotIn("output/part", json.dumps(result))
                        self.assertNotIn("Do not persist", json.dumps(result))
        self.assertFalse(team_history.open_runs(self.db))

    def test_explicit_quota_goal_spares_codex_without_spurious_shared_split(self):
        for case in SHAPES:
            split, one = manifests(case, priority="quota")
            result = self.compare(split, one)
            chosen = result["selection"]
            self.assertEqual(chosen["manifest"], "single" if case == "usage" else "file")
            plan = (
                result["comparison"]["single"]
                if chosen["manifest"] == "single"
                else result["plans"][chosen["strategy"]]
            )
            self.assertEqual(plan["codex_blocks"], [])
            self.assertEqual(plan["host_work_s"], 0)
            for raw in (split, one):
                raw["urgent"] = True
            urgent = self.compare(split, one)["comparison"]
            self.assertEqual(urgent["decision"]["priority"], "speed")
            self.assertEqual(urgent["decision"]["recommended"], "single")
            self.assertEqual(urgent["single"]["codex_blocks"], ["whole"])

    def test_exhaustion_and_local_only_leave_non_codex_competition_open(self):
        self.week["left_pct"] = 0
        for goal in ("speed", "balanced", "quota"):
            result = self.compare(*manifests(priority=goal))["comparison"]
            self.assertNotIn("codex", result["authors"])
            self.assertEqual(result["decision"]["recommended"], "file")
        self.week["left_pct"] = 80
        single = self.compare(*manifests(local_only=True))["comparison"]
        self.assertEqual(set(single["authors"]), {"opencode2"})
        self.snap["local"]["active"] = self.conf["max_local"]
        self.assertIsNone(self.compare(*manifests(local_only=True))["selection"]["manifest"])
        with self.assertRaisesRegex(ValueError, "No eligible manifest"):
            self.compare(*manifests(local_only=True), action="start")
        self.assertFalse(team_history.open_runs(self.db))

    def test_do_not_reclassify_review_or_mixed_work_and_tests_as_short_writes(self):
        raw, _ = manifests()
        raw["solo_s"] = 190
        for b in raw["blocks"]:
            b["via"] = "auto"
        short = self.team("plan", doc=raw)["decision"]
        self.assertTrue(short["short"])
        self.assertEqual(short["recommended"], "solo")
        raw["blocks"][-1]["role"] = "tests"
        other = self.team("plan", doc=raw)["decision"]
        self.assertFalse(other["short"])
        self.assertNotEqual(other["recommended"], "solo")
        review = workload(block("a", role="review"), block("b", role="research"), solo_s=120)
        self.assertFalse(self.team("plan", doc=review)["decision"]["short"])

    def test_threshold_and_whole_estimates_only(self):
        for size, expected in ((210, True), (210.1, False), (211, False)):
            split, single = manifests()
            single["blocks"][0]["seconds"] = size
            pair = self.compare(split, single)["comparison"]
            self.assertEqual(pair["decision"]["short"], expected)
            self.assertEqual(pair["decision"]["recommended"], "single")
            self.assertGreater(pair["decision"]["cold_margin_s"], 208)
            self.assertFalse(self.team("plan", doc=split)["decision"]["short"])
        self.conf["short_work_s"] = 0
        self.assertEqual(self.compare(*manifests())["selection"]["manifest"], "file")
        self.assertFalse(self.call("recommend", "--kind", "sql", "--work-s", "25")["short"])

    def test_route_estimate_overrides_generic_seconds_for_the_selected_author(self):
        for generic, codex, short in ((105, 250, False), (250, 105, True)):
            split, one = manifests()
            one["blocks"][0].update(agent="codex", seconds=generic, estimates_s={"codex": codex})
            pair = self.compare(split, one)["comparison"]
            self.assertEqual(pair["decision"]["whole_work_s"], codex)
            self.assertEqual(pair["decision"]["short"], short)
            self.assertEqual(pair["single"]["assignment"]["whole"]["short"], short)
            self.assertEqual(pair["decision"]["recommended"], "single" if short else "file")

    def test_replan_cannot_turn_the_last_fragment_into_a_whole_task(self):
        doc = workload(
            block("done", via="coordinator"),
            block("part", 60, via="child", targets=["output/part.sql"], agent="codex"),
            language="sql",
            solo_s=350,
            external_check=True,
        )
        team = self.start(doc)
        job = self.team("launch", team, "--only", "done", doc=doc)["results"]["done"]["job"]
        self.team("done", team, job, "--outcome", "accepted")
        result = self.team("replan", team, doc=doc)
        self.assertEqual(result["scope"], "pending_only")
        self.assertIsNone(result["decision"]["whole_work_s"])
        self.assertFalse(result["plan"]["assignment"]["part"]["short"])

    def test_advice_matches_scope_and_warns_about_target_runtime(self):
        self.week["left_pct"] = 1
        for kind, lang, family, check in (
            ("implementation", "sql", "sql", "scale_and_query_plan"),
            ("js", "mixed", "javascript", "safe_integers_per_field"),
            ("implementation", "javascript", "javascript", "sparse_inputs"),
            ("cli", "python", "cli", "target_runtime_and_line_endings"),
            ("tests", "python", "tests", "mutation_survivors"),
        ):
            flags = [
                "--kind",
                kind,
                "--language",
                lang,
                "--work-s",
                "130",
                "--independent",
                "--external-check",
                "--critical",
            ]
            advice = self.call("recommend", *flags)
            self.assertEqual(advice["family"], family)
            self.assertEqual(advice["recommended"], "codex")
            self.assertEqual(advice["strategy"], "single_owner")
            self.assertTrue(advice["paired_evidence"]["advisory_only"])
            self.assertIn("using_advisory_reserve", advice["reasons"])
            self.assertNotIn("off_critical_path", advice["reasons"])
            self.assertIn(check, advice["checks"])
            self.assertEqual(advice["checks"].count("independent_regression"), 1)
            self.assertEqual(advice["guard_count"], 1)
            self.assertEqual(self.call("status", *flags)["advice"]["recommended"], "codex")
        self.assertTrue(self.call("status", "--critical")["advice"]["critical"])
        self.assertIsNone(
            self.call("recommend", "--kind", "cli", "--language", "go")["paired_evidence"]
        )
        self.assertIsNone(self.call("recommend", "--kind", "unknown")["paired_evidence"])
        self.assertFalse(self.call("recommend", "--kind", "review", "--work-s", "20")["short"])

    def test_invalid_cutoffs_and_bad_estimates_are_rejected(self):
        for size in (True, 0, -1, float("nan"), float("inf"), "100", 10**12 + 1):
            with self.subTest(size=size), self.assertRaises(ValueError):
                recommendation.recommend(self.conf, self.snap, work_s=size)
        for size in (-1, True, 0.5, "1", 10**12 + 1):
            (self.one.parent / "preferences.json").write_text(json.dumps(dict(short_work_s=size)))
            with self.subTest(size=size), self.assertRaises(ValueError):
                settings.config()

    def test_auto_start_restores_only_selected_file_and_routes(self):
        split, one = manifests()
        started = self.compare(split, one, "start")
        team = started["team"]
        self.assertEqual(started["manifest"], "single")
        self.assertFalse(started["launched"])
        self.assertEqual(set(started["plan"]["assignment"]), {"whole"})
        self.assertFalse(team_history.jobs(self.db, team))
        dispatch.orca.return_value["worktree"]["id"] = "fixture"
        preview = self.team("launch", team, *self.option, "--dry-run", doc=split)
        self.assertEqual(preview["preflight"]["whole"]["targets"], 3)
        self.assertFalse(team_history.jobs(self.db, team))
        self.week["left_pct"] = 0
        state = self.team("next", team)
        self.assertEqual(state["ready"], [])
        self.assertIn("whole", state["blocked"])
        self.assertNotIn("codex", state["reconsider"].values())
        preview = self.team("launch", team, *self.option, "--dry-run", doc=split)
        self.assertEqual(preview["results"], {})
        self.assertFalse(team_history.jobs(self.db, team))
        one["blocks"][0]["brief"] += " changed"
        self.one.write_text(json.dumps(one))
        with self.assertRaisesRegex(ValueError, "Manifest changed"):
            self.team("launch", team, *self.option, "--dry-run", doc=split)
        with self.assertRaisesRegex(ValueError, "forced strategy"):
            self.team("start", *self.option, "--strategy", "parallel", doc=split)

    def test_saved_split_not_replaced_by_single_on_launch(self):
        self.week["left_pct"] = 0
        split, single = manifests()
        for b in split["blocks"]:
            b["agent"] = "cursor"
        single["blocks"][0]["agent"] = "cursor"
        start = self.compare(split, single, "start")
        self.assertEqual(start["manifest"], "file")
        self.assertEqual(list(start["plan"]["assignment"]), ["part0", "part1", "part2"])
        self.week["left_pct"] = 80
        dispatch.orca.return_value["worktree"]["id"] = "fixture"
        preview = self.team("launch", start["team"], *self.option, "--dry-run", doc=split)
        self.assertEqual(set(preview["preflight"]), {"part0", "part1", "part2"})
        self.assertEqual(set(self.compare(split, single)["comparison"]["authors"]), {"cursor"})

    def test_prior_uses_nearest_rank_and_only_comparable_runs(self):
        rows = [
            (
                dict(plan=dict(signature="same", duration_s=10)),
                dict(comparable=i != 99, first_pass=i != 1, wall_s=i),
            )
            for i in (20, 1, 6, 10, 11, 99)
        ]
        with patch("team_history.completed", return_value=rows):
            history = team_history.prior(self.db, 30)["same"]
        self.assertEqual(history, observation(n=5, first=80, p80=1.1))

    def test_stats_keep_different_acceptance_contracts_separate(self):
        groups = [(False, 0), (False, 1), (True, 1), (True, 2)]
        runs = [
            (
                dict(
                    strategy="solo",
                    revision=1,
                    doc=dict(
                        kind="tests",
                        language="python",
                        complexity="bounded",
                        critical=critical,
                        guard_count=count,
                    ),
                ),
                dict(
                    id=str(n),
                    status="accepted",
                    single_child=False,
                    peak=1,
                    wall_s=50,
                    estimate_error_s=0,
                    first_pass=True,
                ),
            )
            for n, (critical, count) in enumerate(groups)
        ]
        with patch("team_history.completed", return_value=runs):
            summary = team_history.stats(self.db, 30)
        self.assertCountEqual([(s["critical"], s["guard_count"]) for s in summary], groups)
        self.assertTrue(all(s["n"] == 1 for s in summary))

    def test_history_overrides_short_default_only_with_reliable_gain(self):
        split, one = manifests()
        result = self.compare(split, one)
        pair = result["comparison"]
        single_key = pair["single"]["signature"]
        split_key = result["plans"][pair["file_strategy"]]["signature"]
        prior = {single_key: observation(), split_key: observation(n=2)}
        with patch("team_history.prior", return_value=prior):

            def decision():
                return self.compare(split, one)["comparison"]["decision"]

            self.assertEqual(decision()["reason"], "cold_start_margin")
            prior[split_key] = observation()
            self.assertEqual(decision()["recommended"], "file")
            prior[split_key] = observation(p80=2)
            slow = decision()
            self.assertEqual(slow["reason"], "slow_tail_risk")
            self.assertEqual(slow["recommended"], "single")
            self.assertGreater(slow["uncertainty_s"], 0)
            prior[split_key] = observation(first=66.7)
            self.assertEqual(decision()["reason"], "first_pass_history")

    def test_whole_author_quality_and_time_use_the_specific_route(self):
        split, one = manifests()
        result = self.compare(split, one)["comparison"]
        key = result["single"]["signature"]
        for history in (observation(first=33.3), observation(median=2, p80=3)):
            with patch("team_history.prior", return_value={key: history}):
                updated = self.compare(split, one)["comparison"]
                self.assertNotEqual(updated["single"]["assignment"]["whole"]["agent"], "codex")
                self.assertEqual(updated["authors"]["codex"]["history"], history)
                self.assertEqual(updated["authors"]["codex"]["source"], "project_ratio")
                self.assertEqual(updated["authors"]["codex"]["p80_s"], 147 * history["p80_ratio"])

    def test_quota_plan_requires_a_real_gain_when_it_saves_no_extra_quota(self):
        split, one = manifests(priority="quota")
        one["blocks"][0]["seconds"] = 85
        for b in split["blocks"] + one["blocks"]:
            b["agent"] = "kimi"
        result = self.compare(split, one)["comparison"]
        self.assertGreater(result["delta_vs_single_s"], 0)
        self.assertLessEqual(result["delta_vs_single_s"], 13)
        self.assertEqual(result["decision"]["reason"], "within_one_handoff")

    def test_prompts_keep_blind_calibration_and_read_only_inputs_clean(self):
        dispatch.orca.return_value["worktree"]["id"] = "fixture"
        for kind, lang, readonly, expected in (
            ("cli", "python", False, "cli"),
            ("implementation", "sql", False, "sql"),
            ("js", "mixed", False, "javascript"),
            ("tests", "python", False, "tests"),
            ("calibration", "sql", False, None),
            ("tests", "python", True, None),
        ):
            args = [
                "dispatch",
                "--agent",
                "codex",
                "--model",
                "gpt-6.3-astra",
                "--effort",
                "medium",
                "--kind",
                kind,
                "--language",
                lang,
            ]
            args.extend(["--read-only"] if readonly else ["--target", "output/part0"])
            text = dispatch.build(self.cli.parse_args(args), self.conf, self.snap, "Brief")[3]
            self.assertTrue(text.endswith("Brief"))
            for family, instruction in recommendation.WORKER_CHECKS.items():
                self.assertEqual(instruction in text, family == expected)
