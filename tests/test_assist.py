"""Offline tests: no real model, server, credentials or account state."""

import json
import sys
import time
from pathlib import Path
from unittest.mock import Mock, patch

from tests.test_team_flow import TeamFixture, block, workload
import experience
import settings
import team_policy
import usage

HOST = ("--host-input-tokens", "8000", "--host-cache-tokens", "2000", "--host-output-tokens", "500")
SAVE = ("--save-tokens", "--direct-tokens", "8000", "--overhead-tokens", "1000")


class Local(TeamFixture):
    def setUp(self):
        super().setUp()
        self.telemetry = Path(self.tmp_folder()) / "server.json"
        self.conf["telemetry_file"] = str(self.telemetry)
        self.load()
        self.model = self.conf["routes"]["opencode2"]["configured"]
        self.adapter = Mock(ROUTE=self.model, MODEL="qwen", RESERVE=500)
        self.adapter.local_config.return_value = {
            "providers": {"litellm": {"models": {"qwen": {"limit": {"context": 9000}}}}}
        }
        self.adapter.source.return_value = "private input\nsecond line"
        self.adapter.run_opencode.side_effect = self.generate
        self.answer = '[[1,2,"private hint"]]'
        for name, result in [
            ("verification.qwen", self.adapter),
            ("discovery.fetch", {"agents": []}),
        ]:
            stub = patch(name, return_value=result)
            stub.start()
            self.addCleanup(stub.stop)

    def generate(self, prompt, stats):
        self.assertIn("1,2 second line", prompt)
        stats["tokens"] = dict(input=90, output=30)
        return self.answer

    def load(self, active=0, queue=0, age=0):
        self.telemetry.write_text(
            json.dumps(dict(active=active, queue=queue, ts=time.time() - age))
        )

    def assist(self, *args):
        return self.call("assist", "private prompt", "-f", "sample.py", *args)

    def test_economy_needs_headroom_and_irreversible_budget_checks(self):
        self.assertEqual(self.assist(*SAVE, "--dry-run")["mode"], "assist")
        self.assertEqual(
            self.assist(*SAVE, "--overhead-tokens", "5400")["reason"], "insufficient_margin"
        )
        with self.assertRaises(ValueError):
            self.assist("--save-tokens", "--overhead-tokens", "400")
        self.load(2)
        self.assertEqual(self.assist(*SAVE)["reason"], "local_capacity")
        self.load(queue=1)
        self.assertEqual(self.assist(*SAVE)["mode"], "direct")
        self.load(age=61)
        self.assertEqual(self.assist()["mode"], "direct")
        self.load()
        self.conf["excluded_agents"] = ["opencode2"]
        self.assertEqual(self.assist()["reason"], "local_preflight_failed")
        self.assertFalse(experience.running(self.db))
        self.adapter.run_opencode.assert_not_called()

    def test_preview_explains_budget_and_never_assumes_unmonitored_server_idle(self):
        self.conf["telemetry_file"] = None
        result = self.assist(*SAVE, "--dry-run")
        self.assertEqual(result["reason"], "configure_telemetry_file")
        self.assertEqual(result["direct_estimate"], 8000)
        self.assertEqual(result["host_budget"], 2024)
        self.adapter.run_opencode.assert_not_called()

    def test_receipt_from_wrong_model_is_not_usable(self):
        with patch("verification.isolated", return_value=('[[1,1,"hint"]]', "other", {})):
            result = self.assist(*SAVE)
        self.assertEqual(result, dict(mode="direct", reason="route_mismatch"))
        self.assertFalse(experience.running(self.db))

    def test_local_source_limits_and_capacity_rechecked_after_preview(self):
        self.adapter.source.return_value = "x" * 10000
        self.assertEqual(self.assist()["mode"], "direct")

        def race(name):
            self.load(queue=2)
            return "test"

        self.adapter.source.side_effect = race
        self.assertEqual(self.assist()["reason"], "local_reservation_blocked")
        self.adapter.run_opencode.assert_not_called()

    def test_verified_pointers_are_not_approval_or_persisted_text(self):
        result = self.assist(*SAVE)
        self.assertEqual(result["untrusted_pointers"], [[1, 2, "private hint"]])
        job = result["id"]
        self.assertEqual(experience.lookup(self.db, job)["status"], "review")
        with self.assertRaisesRegex(ValueError, "--checked"):
            self.call("record", job, "--outcome", "accepted")
        with self.assertRaises(ValueError):
            self.call(
                "record", job, "--outcome", "accepted", "--checked", "--host-input-tokens", "5"
            )
        rec = self.call("record", job, "--outcome", "accepted", "--checked", *HOST)
        self.assertEqual(rec["metrics"]["input_tokens"], 90)
        self.assertEqual(rec["metrics"]["direct_estimate_tokens"], 8000)
        (row,) = self.call("stats", "--strategy", "save_tokens", "--project")
        self.assertEqual(row["median_host_tokens"], 6500)
        self.assertNotIn("private", str(list(self.db.iterdump())))
        self.call("record", job, "--outcome", "defect")
        self.assertEqual(self.assist()["reason"], "quality_history")
        self.assertEqual(self.assist(*SAVE)["reason"], "quality_history")

    def test_unknown_does_not_free_slot_or_launch_cloud_fallback(self):
        self.adapter.run_opencode.side_effect = TimeoutError()
        result = self.assist()
        self.assertEqual(result["reason"], "unknown_check_slots")
        (row,) = experience.running(self.db)
        self.assertEqual(row["status"], "unknown")
        self.assertEqual(self.call("slots")["slots_left"], 1)
        self.call("record", result["id"], "--outcome", "infra", "--confirmed-inactive")
        self.assertFalse(experience.running(self.db))

    def test_bad_empty_stale_or_huge_hints_never_reach_coordinator(self):
        for answer in (
            "no",
            "[]",
            '[[1,3,"bad"]]',
            '[[true,1,"bad"]]',
            json.dumps([[1, 1, "x" * 1024]]),
        ):
            self.answer = answer
            self.assertEqual(self.assist()["mode"], "direct")
        self.assertEqual(self.adapter.run_opencode.call_count, 3)
        self.answer = '[[1,1,"hint"]]'
        self.adapter.source.side_effect = ["line\nsecond line", "changed"]
        result = self.call("assist", "question", "--kind", "docs", "-f", "sample.py")
        self.assertEqual(result["reason"], "invalid_or_stale_pointers")

    def test_direct_observations_cap_the_forecast_without_creating_workers(self):
        for i in range(3):
            self.call("direct", "--outcome", "accepted", "--elapsed-s", "15", "--checked", *HOST)
        self.assertFalse(experience.running(self.db))
        self.assertEqual(
            self.assist(*SAVE, "--overhead-tokens", "4300")["reason"], "insufficient_margin"
        )
        self.assertEqual(
            self.assist("--save-tokens", "--overhead-tokens", "1500", "--dry-run")["mode"], "assist"
        )
        with self.assertRaises(ValueError):
            self.call(
                "direct",
                "--outcome",
                "accepted",
                "--elapsed-s",
                "15",
                "--checked",
                *HOST,
                "--host-cache-tokens",
                "9000",
            )
        self.adapter.run_opencode.assert_not_called()

    def test_repeated_verification_cost_overrides_optimistic_estimate(self):
        for i in range(3):
            result = self.assist(*SAVE)
            self.call("record", result["id"], "--outcome", "accepted", "--checked", *HOST)
        self.assertEqual(self.assist(*SAVE)["reason"], "host_history")
        self.assertEqual(self.adapter.run_opencode.call_count, 3)

    def test_recovery_requires_dead_client_and_owner_and_fresh_idle(self):
        job = experience.reserve(
            self.db,
            self.conf,
            "opencode2",
            self.model,
            None,
            "search",
            "python",
            "bounded",
            "isolated",
        )
        args = ("slots", "--release", job, "--confirmed-inactive", "--confirmed-owner-gone")
        with self.assertRaisesRegex(ValueError, "recent"):
            self.call(*args)
        with self.db:
            self.db.execute("UPDATE jobs SET updated=updated-7200,started=started-7200")
        self.assertEqual(self.call("status", "--brief")["stale_local"], 1)
        with self.assertRaisesRegex(ValueError, "owner_current"):
            self.call(*args)
        with self.db:
            self.db.execute("UPDATE jobs SET owner=?", (settings.digest("lost"),))
        with self.assertRaisesRegex(ValueError, "client_present"):
            self.call(*args)
        with patch("slots.client_state", return_value="gone"):
            with patch(
                "discovery.fetch",
                return_value={"agents": [{"orcaSessionId": "lost", "state": "running"}]},
            ):
                with self.assertRaisesRegex(ValueError, "owner_present"):
                    self.call(*args)
            with patch("discovery.fetch", return_value=None):
                with self.assertRaisesRegex(ValueError, "owner_unknown"):
                    self.call(*args)
            for sample in [(0, 0, 90), (0, 1, 0), (1, 0, 0)]:
                self.load(*sample)
                with self.assertRaisesRegex(ValueError, "need_fresh_idle_server"):
                    self.call(*args)
            self.load()
            with self.assertRaisesRegex(ValueError, "Confirm"):
                self.call(*args[:-1])
            self.assertTrue(self.call(*args)["released"])
            with self.assertRaises(ValueError):
                self.call(*args)
        self.assertFalse(experience.running(self.db))

    def test_legacy_lost_team_isolation_never_unlocks_dependency(self):
        doc = workload(
            block(role="research", via="ask"), block("next", via="coordinator", after=["logic"])
        )
        team = self.start(doc)
        with patch("orchestrator.isolated", side_effect=TimeoutError()):
            self.team("launch", team, doc=doc)
        (row,) = experience.running(self.db)
        with self.db:
            self.db.execute("DELETE FROM local_clients")
            self.db.execute("UPDATE jobs SET updated=updated-7200,started=started-7200")
        with patch.dict("os.environ", {"ORCA_AGENT_SESSION_ID": "new_session"}):
            self.call(
                "slots", "--release", row["id"], "--confirmed-inactive", "--confirmed-owner-gone"
            )
        self.assertFalse(self.team("next", team)["ready"])
        self.assertEqual(experience.lookup(self.db, row["id"])["status"], "infra")

    def test_host_totals_once_and_missing_worker_tokens_are_unknown(self):
        doc = workload(block(via="coordinator"))
        team = self.start(doc)
        job = self.team("launch", team, doc=doc)["results"]["logic"]["job"]
        self.team("done", team, job, "--outcome", "accepted", "--input-tokens", "123")
        result = self.team("finish", team, *HOST, check=[sys.executable, "-B", "-c", "pass"])
        self.assertEqual(result["uncached_plus_output"]["total"], 6500)
        bucket = dict(
            agent="codex",
            billing="subscription",
            attempts=2,
            samples={},
            observed=dict(input_tokens=300, cache_tokens=150, output_tokens=50),
        )
        self.assertIsNone(usage.breakdown(result["host_usage"], [bucket])["total"])
        bucket["samples"] = dict.fromkeys(bucket["observed"], 2)
        self.assertEqual(usage.breakdown(result["host_usage"], [bucket])["total"], 6700)
        self.assertEqual(
            usage.breakdown(result["host_usage"], [dict(bucket, billing="local")])["total"], 6500
        )

    def test_quota_prefers_measured_full_totals_only_at_equal_quality_and_time(self):
        a = dict(
            eligible=True,
            expected_s=100,
            p80_s=None,
            delegated=[],
            pressured=[],
            codex_blocks=[],
            host_work_s=0,
            subscription_blocks=[],
            history=dict(n=3, token_n=3, median_tokens=7000, first_pass_pct=100),
        )
        b = dict(a, codex_blocks=["x"], history=dict(a["history"], median_tokens=4000))

        def choose(**kw):
            return team_policy.best(
                dict(priority="quota", urgent=False), dict(a=a, b=dict(b, **kw)), dict(a=0, b=1)
            )

        self.assertEqual(choose(), "b")
        self.assertEqual(choose(expected_s=101), "a")
        self.assertEqual(choose(pressured=["x"]), "a")
        self.assertEqual(choose(history=dict(b["history"], token_n=2)), "a")
        self.assertEqual(choose(history=dict(b["history"], first_pass_pct=60)), "a")

    def test_speed_margin_only_for_certified_independent_modules(self):
        doc = workload(
            *(
                block("module" + str(i), s, targets=[str(i) + ".py"])
                for i, s in enumerate([85, 95, 100])
            ),
            coupling="independent",
            external_check=True,
            priority="speed",
            solo_s=250,
        )
        with patch("team_plan.child_available", return_value=True):
            result = self.team("plan", doc=doc)
            self.assertEqual(result["recommended"], "parallel")
            self.assertEqual(result["decision"]["cold_margin_s"], 132.3)
            for change in [
                dict(priority="balanced"),
                dict(priority="quota"),
                dict(coupling="shared"),
                dict(external_check=False),
                dict(critical=True),
            ]:
                self.assertEqual(self.team("plan", doc=dict(doc, **change))["recommended"], "solo")
