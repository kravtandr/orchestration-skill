"""Offline coordination tests. Never starts a real worker or reads live account data."""

import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import experience
import orchestrator
import team_history as ledger
import team_plan as planner

from tests.test_analytics import State
from tests.test_recommend_policy import make_snap


def block(key="logic", seconds=60, **kw):
    return dict(id=key, brief="Do not persist this text " + key, seconds=seconds, **kw)


def workload(*blocks, **kw):
    return dict(
        dict(startup_s=5, integration_s=7, verify_s=10, blocks=list(blocks), language="python"),
        **kw,
    )


class TeamFixture(State):
    def setUp(self):
        super().setUp()
        self.snap = make_snap()
        self.manifest = Path(self.tmp_folder()) / "spec.json"
        for name in (
            "dispatch.guard_worker",
            "discovery.discover",
            "dispatch.discover",
            "dispatch.orca",
        ):
            stub = patch(name)
            mock = stub.start()
            self.addCleanup(stub.stop)
            if name.endswith("discover"):
                mock.return_value = self.snap
            if name == "dispatch.orca":
                mock.return_value = {
                    "worktree": {
                        "path": str(Path.cwd()),
                        "identity": {"executionHostId": "local"},
                        "git": True,
                    }
                }
        self.cli = orchestrator.parser()

    def tmp_folder(self):
        return os.environ["ADAPTIVE_HOME"]

    def call(self, *args, doc=None, check=()):
        args = list(args)
        if doc is not None:
            self.manifest.write_text(json.dumps(doc))
            args.extend(["--file", str(self.manifest)])
        return orchestrator.run(self.cli.parse_args(args), self.db, self.conf, check)

    def team(self, *args, **kw):
        return self.call("team", *args, **kw)

    def start(self, doc, *args):
        return self.team("start", *args, doc=doc)["team"]


class Team(TeamFixture):
    def test_compare_balanced_and_bottleneck(self):
        doc = workload(
            block(via="coordinator"),
            block("checks", 45, role="tests", targets=["tests/new_one.py"]),
        )
        data = self.team("plan", doc=doc)
        self.assertEqual(set(data["plans"]), set(planner.PLANS))
        self.assertEqual(data["recommended"], "tests")
        self.assertEqual(data["plans"]["tests"]["duration_s"], 77)
        self.assertEqual(data["plans"]["solo"]["duration_s"], 115)
        self.assertEqual(data["plans"]["tests"]["assignment"]["checks"]["via"], "child")
        doc["integration_s"] = 50
        self.assertEqual(self.team("plan", doc=doc)["recommended"], "solo")
        self.assertFalse(ledger.open_runs(self.db))
        self.assertFalse(experience.running(self.db))

    def test_solo_lifecycle_and_recovery(self):
        doc = workload(block(via="coordinator", targets=["sensitive-name.py"]))
        team = self.start(doc)
        self.assertEqual(self.call("status")["open_teams"][0]["id"], team)
        self.assertFalse(self.team("launch", team, "--dry-run", doc=doc)["results"])
        job = self.team("launch", team, doc=doc)["results"]["logic"]["job"]
        self.assertFalse(self.team("launch", team, doc=doc)["results"])
        self.assertFalse(experience.running(self.db))
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.reserve(["sensitive-name.py"])
        with self.assertRaises(ValueError):
            self.team("abort", team)
        self.team("done", team, job, "--outcome", "accepted")
        self.assertTrue(self.team("next", team)["finish_ready"])
        with self.assertRaises(ValueError):
            self.team("finish", team, check=[sys.executable, "-B", "-c", "raise SystemExit(2)"])
        metrics = self.team("finish", team, check=[sys.executable, "-B", "-c", "pass"])
        self.assertEqual(metrics["checks"], 2)
        self.assertFalse(metrics["first_pass"])
        self.assertGreater(metrics["verify_s"], 0)
        self.assertNotIn("Do not persist", str(list(self.db.iterdump())))
        self.assertNotIn("sensitive-name", str(list(self.db.iterdump())))
        self.assertFalse(ledger.open_runs(self.db))
        self.assertFalse(experience.stats(self.db))
        self.call("record", job, "--outcome", "defect")
        self.assertEqual(self.team("stats", team)["status"], "defect")

    def test_native_slot_is_explicit_and_recovery_is_honest(self):
        doc = workload(block(role="research", via="native"))
        self.assertIsNone(self.team("plan", doc=doc)["recommended"])
        flags = ("--native-slots", "1")
        team = self.start(doc, *flags)
        self.assertFalse(self.team("launch", team, doc=doc)["results"])
        result = self.team("launch", team, *flags, doc=doc)["results"]["logic"]
        job = result["job"]
        self.assertEqual(result["action"], "spawn_agent")
        self.assertFalse(result["launched"])
        self.assertIn("Read only", result["host_args"]["message"])
        self.assertEqual(len(experience.running(self.db)), 1)
        with self.assertRaises(ValueError):
            self.call("record", job, "--outcome", "accepted")
        with self.assertRaises(ValueError):
            self.team("done", team, job, "--outcome", "accepted")
        out = self.team(
            "done", team, job, "--outcome", "accepted", "--native-id", "actual-native-handle"
        )
        self.assertEqual(out["proof"], "reported")
        self.assertFalse(experience.running(self.db))
        self.assertNotIn("actual-native-handle", str(list(self.db.iterdump())))

    def test_isolated_answer_waits_for_review(self):
        doc = workload(
            block(role="research", via="ask"), block("next", via="coordinator", after=["logic"])
        )
        model = self.conf["routes"]["opencode2"]["configured"]
        with (
            patch("verification.inspect_local", return_value={"model": model}),
            patch("orchestrator.inspect_local"),
            patch(
                "orchestrator.isolated",
                return_value=("TEXT LOCAL SECRET", model, {"input_tokens": 8}),
            ),
        ):
            team = self.start(doc)
            receipt = self.team("launch", team, doc=doc)["results"]["logic"]
            self.assertEqual(receipt["answer"], "TEXT LOCAL SECRET")
            self.assertFalse(self.team("next", team)["ready"])
            self.call("record", receipt["id"], "--outcome", "accepted")
            self.assertEqual(self.team("next", team)["ready"], ["next"])
            self.assertNotIn("TEXT LOCAL SECRET", str(list(self.db.iterdump())))

    def test_direct_ask_checks_fresh_load_before_generation(self):
        path = Path(self.tmp_folder()) / "telemetry.json"
        self.conf["telemetry_file"] = str(path)
        path.write_text(json.dumps({"ts": time.time(), "active": 2}))
        with patch("orchestrator.inspect_local"), patch("orchestrator.isolated") as call:
            with self.assertRaisesRegex(ValueError, "Local capacity"):
                self.call("ask", "check")
            call.assert_not_called()
        self.assertFalse(experience.running(self.db))
        # Saturated local inference cannot stop independent subscription work.
        self.reserve()

    def test_simultaneous_connections_share_only_the_local_limit(self):
        routes = [("codex", "worker")] * 8 + [
            ("opencode2", "worker"),
            ("opencode2", "isolated"),
        ] * 3
        gate = threading.Barrier(len(routes))

        def attempt(route):
            agent, mode = route
            with closing(experience.connect()) as db:
                gate.wait(10)
                try:
                    experience.reserve(
                        db, self.conf, agent, "model", None, "tests", "python", "bounded", mode
                    )
                except ValueError as error:
                    if agent != "opencode2" or "Local capacity" not in str(error):
                        raise
                    return "busy"
                return agent

        with ThreadPoolExecutor(max_workers=len(routes)) as pool:
            outcomes = list(pool.map(attempt, routes))
        self.assertEqual(outcomes.count("codex"), 8)
        self.assertEqual(outcomes.count("opencode2"), 2)
        self.assertEqual(outcomes.count("busy"), 4)
        self.assertEqual(len(experience.running(self.db)), 10)

    def test_same_task_cannot_be_claimed_twice(self):
        doc = workload(block(role="research", via="native"))
        run = ledger.load(self.db, self.start(doc, "--native-slots", "2"))
        gate = threading.Barrier(2)

        def invoke(i):
            with closing(experience.connect()) as db:
                gate.wait(3)
                try:
                    return experience.reserve(
                        db,
                        self.conf,
                        "codex",
                        "host",
                        None,
                        "search",
                        "python",
                        "bounded",
                        "native",
                        team_claim=ledger.claim(run, "logic", 2),
                    )
                except ValueError:
                    return None

        with ThreadPoolExecutor(max_workers=2) as p:
            self.assertEqual(sum(bool(j) for j in p.map(invoke, range(2))), 1)
        self.assertEqual(len(experience.running(self.db)), 1)
        self.assertEqual(len(ledger.jobs(self.db, run["id"])), 1)
