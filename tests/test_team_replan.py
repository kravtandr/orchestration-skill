"""Session, acceptance and recovery invariants against an isolated history database."""

import copy
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import experience
import team_history as ledger
import team_plan as planner

from tests.test_team_flow import TeamFixture, block, workload

HOST = ("--native-slots", "1")
OK = [sys.executable, "-B", "-c", "pass"]


class Replanning(TeamFixture):
    def launch(self, team, doc, key):
        return self.team("launch", team, *HOST, "--only", key, doc=doc)["results"][key]["job"]

    def done(self, team, job, native=None):
        flags = ["--native-id", native] if native else []
        return self.team("done", team, job, "--outcome", "accepted", *flags)

    def pair(self):
        doc = workload(
            block("work", via="coordinator", targets=["new-target.py"]),
            block("review", role="review", via="native", after=["work"]),
            require_review=True,
        )
        team = self.start(doc, *HOST)
        first = self.launch(team, doc, "work")
        self.assertEqual(self.team("next", team, *HOST)["blocked"]["review"], ["after:work"])
        self.done(team, first)
        self.done(team, self.launch(team, doc, "review"), "first-agent")
        self.assertTrue(self.team("next", team)["finish_ready"])
        self.call("record", first, "--outcome", "defect")
        self.assertFalse(self.team("next", team)["finish_ready"])
        return team, doc

    def test_defect_and_stale_review_reopened_separately(self):
        team, doc = self.pair()
        self.team("replan", team, "--retry", "work", doc=doc)
        self.done(team, self.launch(team, doc, "work"))
        status = self.team("next", team, *HOST)
        self.assertIn("stale_after_dependency_change", status["blocked"]["review"])
        self.assertFalse(status["finish_ready"])
        with self.assertRaisesRegex(ValueError, "approved"):
            self.team("finish", team, check=OK)
        self.team("replan", team, *HOST, "--retry", "review", doc=doc)
        self.done(team, self.launch(team, doc, "review"), "fresh-agent")
        metrics = self.team("finish", team, check=OK)
        self.assertEqual(metrics["status"], "accepted")
        self.assertEqual(metrics["retries"], 2)
        self.assertFalse(metrics["first_pass"])
        self.assertFalse(metrics["comparable"])
        self.assertIsNone(metrics["expected_s"])
        self.assertGreater(metrics["initial"]["expected_s"], 0)
        self.assertEqual([r["revision"] for r in metrics["timeline"]], [1, 1, 2, 3])
        self.assertFalse(ledger.prior(self.db, 45))
        self.assertTrue(self.team("stats")[0]["replanned"])

    def test_reopening_chain_in_one_pass_still_orders_attempts(self):
        team, doc = self.pair()
        self.team("replan", team, *HOST, "--retry", "work", "--retry", "review", doc=doc)
        self.assertEqual(self.team("next", team, *HOST)["ready"], ["work"])
        self.done(team, self.launch(team, doc, "work"))
        self.assertFalse(self.team("next", team, *HOST)["finish_ready"])
        self.assertEqual(self.team("next", team, *HOST)["ready"], ["review"])
        self.done(team, self.launch(team, doc, "review"), "second-agent")
        self.assertTrue(self.team("next", team, *HOST)["finish_ready"])

    def test_transitive_staleness(self):
        doc = workload(
            block("one", via="coordinator"),
            block("two", via="coordinator", after=["one"]),
            block("three", via="coordinator", after=["two"]),
            block("four", via="coordinator", after=["three"]),
        )
        team = self.start(doc)
        jobs = []
        for key in ("one", "two", "three"):
            jobs.append(self.launch(team, doc, key))
            self.done(team, jobs[-1])
        self.call("record", jobs[0], "--outcome", "defect")
        status = self.team("next", team)
        self.assertFalse(status["ready"])
        self.assertEqual(status["blocked"]["four"], ["after:three"])
        self.assertIn("stale_after_dependency_change", status["blocked"]["three"])

    def test_review_must_cover_all_writes_even_after_partial_acceptance(self):
        doc = workload(
            block("work", via="coordinator", targets=["target.py"]),
            block("advice", role="review", via="native"),
            block("final", role="review", after=["work"]),
            require_review=True,
        )
        team = self.start(doc, *HOST)
        self.done(team, self.launch(team, doc, "advice"), "unrelated-opinion")
        self.done(team, self.launch(team, doc, "work"))
        with self.assertRaisesRegex(ValueError, "eligible"):
            self.team("replan", team, "--strategy", "solo", doc=doc)
        with self.assertRaisesRegex(ValueError, "drop review"):
            self.team("replan", team, doc=dict(doc, require_review=False))

    def test_replan_preserves_started_jobs_and_keeps_retry_opt_in(self):
        doc = workload(block("active", via="coordinator"), block("todo", via="coordinator"))
        team = self.start(doc)
        before = ledger.load(self.db, team)
        job = self.launch(team, doc, "active")
        changed = copy.deepcopy(doc)
        changed["blocks"][0]["brief"] = "other scope"
        with self.assertRaisesRegex(ValueError, "Preserve"):
            self.team("replan", team, doc=changed)
        with self.assertRaisesRegex(ValueError, "settled"):
            self.team("replan", team, "--retry", "active", doc=doc)
        doc["blocks"].append(block("extra", via="coordinator"))
        doc["blocks"][1]["brief"] = "smaller task"
        result = self.team("replan", team, doc=doc)
        self.assertEqual(result["revision"], 2)
        self.assertEqual(result["scope"], "pending_only")
        self.assertEqual(self.team("next", team)["active"]["active"]["id"], job)
        with self.assertRaisesRegex(ValueError, "Plan changed"):
            experience.reserve(
                self.db,
                self.conf,
                "codex",
                "host",
                None,
                "search",
                "python",
                "bounded",
                "native",
                team_claim=ledger.claim(before, "todo", 2),
            )
        self.assertEqual(len(ledger.jobs(self.db, team)), 1)
        self.team("done", team, job, "--outcome", "rejected")
        with self.assertRaisesRegex(ValueError, "Keep original"):
            self.team("replan", team, doc=workload(*doc["blocks"][1:]))
        self.team("replan", team, doc=doc)
        self.assertIn("explicit_retry", self.team("next", team)["blocked"]["active"])
        self.team("replan", team, "--retry", "active", doc=doc)
        self.assertEqual(self.team("next", team)["ready"], ["active"])

    def test_cannot_weaken_local_only_for_any_pending_work(self):
        doc = workload(block(local_only=True, via="coordinator"))
        team = self.start(doc)
        for altered in (
            workload(block(via="coordinator")),
            workload(block(via="native", role="review")),
        ):
            with self.assertRaisesRegex(ValueError, "local-only"):
                self.team("replan", team, *HOST, doc=altered)
        root = self.start(workload(block(via="coordinator"), local_only=True))
        with self.assertRaisesRegex(ValueError, "local-only"):
            self.team("replan", root, doc=doc)

    def test_race_on_account_or_file_aborts_reservation(self):
        doc = workload(block(via="native", role="review"))
        team = self.start(doc, *HOST)
        run = ledger.load(self.db, team)
        self.snap["limits"]["codex"]["account"] = "different"
        status = self.team("next", team, *HOST)
        self.assertFalse(status["ready"])
        self.assertIn("route_changed", status["blocked"]["logic"])
        for change, expected in (
            (dict(route=planner.account_route(self.conf, self.snap, "codex")), "Billing"),
            (dict(inputs=["different.py"]), "declared files"),
        ):
            with self.assertRaisesRegex(ValueError, expected):
                experience.reserve(
                    self.db,
                    self.conf,
                    "codex",
                    "host",
                    None,
                    "review",
                    "python",
                    "bounded",
                    "native",
                    team_claim=ledger.claim(run, "logic", 1),
                    **change,
                )
        self.assertFalse(ledger.jobs(self.db, team))
        self.assertFalse(experience.running(self.db))

    def test_owner_scope_abort_and_check_recovery(self):
        doc = workload(block(via="coordinator"))
        team = self.start(doc)
        with patch.dict(os.environ, {"ORCA_AGENT_SESSION_ID": "other"}):
            self.assertFalse(ledger.open_runs(self.db))
            for action in ("next", "abort"):
                with self.assertRaisesRegex(ValueError, "Unknown team"):
                    self.team(action, team)
        with self.db:
            self.db.execute("UPDATE team_runs SET status='checking' WHERE id=?", (team,))
        with self.assertRaisesRegex(ValueError, "checking"):
            self.team("abort", team)
        self.team("abort", team, "--confirmed-inactive")
        metrics = self.team("stats", team)
        self.assertEqual(metrics["status"], "aborted")
        self.assertFalse(metrics["first_pass"])
        self.assertEqual(metrics["attempts"], 0)
        self.assertFalse(ledger.open_runs(self.db))

    def test_final_check_requires_the_same_worktree_even_with_a_shared_project_key(self):
        doc = workload(block(via="coordinator"))
        team = self.start(doc)
        self.team("replan", team, doc=doc)
        self.done(team, self.launch(team, doc, "logic"))
        shared = experience.project()
        with (
            patch("experience.project", return_value=shared),
            patch("team_history.Path.cwd", return_value=self.manifest.parent),
        ):
            with self.assertRaisesRegex(ValueError, "original parent"):
                self.team("finish", team, check=OK)
        self.assertTrue(self.team("next", team)["finish_ready"])

    def test_change_during_parent_verification_cannot_be_accepted(self):
        doc = workload(block(via="coordinator"))
        team = self.start(doc)
        job = self.launch(team, doc, "logic")
        self.done(team, job)
        with self.assertRaisesRegex(ValueError, "remains open"):
            self.team(
                "finish",
                team,
                check=[
                    sys.executable,
                    "-B",
                    "-c",
                    "import sqlite3,os; db=sqlite3.connect(os.path.join(os.environ['ADAPTIVE_HOME'],'history.sqlite3')); "
                    "db.execute(\"UPDATE jobs SET status='defect'\");db.commit()",
                ],
            )
        self.assertFalse(self.team("next", team)["finish_ready"])
        self.assertEqual(ledger.load(self.db, team)["status"], "open")

    def test_unknown_never_replayed_and_stale_brief_refused(self):
        doc = workload(block(via="coordinator"))
        team = self.start(doc)
        with self.assertRaisesRegex(ValueError, "Manifest changed"):
            self.team("launch", team, doc=workload(block(via="coordinator", seconds=123)))
        job = self.launch(team, doc, "logic")
        experience.update(self.db, job, "unknown")
        self.assertFalse(self.team("launch", team, doc=doc)["results"])
        with self.assertRaisesRegex(ValueError, "settled"):
            self.team("replan", team, "--retry", "logic", doc=doc)
        with self.assertRaisesRegex(ValueError, "uncertain"):
            self.team("abort", team, "--confirmed-inactive")

    def test_duplicate_json_keys_and_invalid_limits(self):
        self.manifest.write_text('{"blocks":[],"blocks":[]}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.team("plan", "--file", str(self.manifest))
        with self.assertRaisesRegex(ValueError, "native slots"):
            self.team("plan", "--native-slots", "-1", doc=workload(block()))
