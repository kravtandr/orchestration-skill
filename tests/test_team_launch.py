"""End-to-end CLI plumbing with a private DB and an offline Orca executable."""

import contextlib
import io
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import orchestrator
import team_history as ledger

from tests.test_team_flow import TeamFixture, block, workload

FLAGS = ("--native-slots", "1")
OK = [sys.executable, "-B", "-c", "pass"]


class Waves(TeamFixture):
    def setUp(self):
        super().setUp()
        self.folder = Path(self.tmp_folder())
        exe = self.folder / "fake_orca"
        exe.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
a=sys.argv[1:]
assert a[:2]==['orchestration','worker-start']
name=a[a.index('--task-title')+1]
agent=a[a.index('--agent')+1]
path=Path(os.environ['ADAPTIVE_HOME'])/(name+'.receipt')
with path.open('x') as f:
    json.dump(dict(argv=a,spec=sys.stdin.read()),f)
if name=='broken':
    print('unexpected response')
else:
    print(json.dumps(dict(ok=True,result=dict(dispatchId='ctx_'+name,agent=agent))))
""")
        exe.chmod(0o700)
        env = patch.dict(os.environ, {"ORCA_CLI_COMMAND": str(exe)})
        env.start()
        self.addCleanup(env.stop)
        registration = patch("acceptance.register")
        self.register = registration.start()
        self.addCleanup(registration.stop)

    def test_parallel_worker_child_host_handshake_and_final_metrics(self):
        doc = workload(
            block("notes", role="research", via="worker", agent="codex", inputs=["README.md"]),
            block(
                "tests",
                role="tests",
                via="child",
                agent="cursor",
                targets=["tests/team-new.py", "tests/team-extra.py"],
            ),
            block("owner", via="coordinator", targets=["team-host.py"]),
            block("approval", via="native", role="review", after=["owner", "tests", "notes"]),
            require_review=True,
            external_check=True,
        )
        team = self.start(doc, *FLAGS)
        pending = self.team("launch", team, *FLAGS, "--dry-run", doc=doc)
        self.assertFalse(pending["partial"], pending)
        self.assertEqual(pending["preflight"]["tests"]["targets"], 2)
        self.assertNotIn("Do not persist", str(pending))
        self.assertFalse(list(self.folder.glob("*.receipt")))
        self.assertFalse(ledger.jobs(self.db, team))
        current = self.team("launch", team, *FLAGS, "--run", "run_TEST", "--skip-setup", doc=doc)
        self.assertFalse(current["partial"], current)
        self.register.assert_called_once()
        results = current["results"]
        self.assertEqual(set(results), {"notes", "tests", "owner"})
        self.assertEqual(results["owner"]["action"], "work_here")
        self.assertEqual(results["notes"]["receipt"]["dispatchId"], "ctx_notes")
        for key in ("notes", "tests"):
            call = json.loads((self.folder / (key + ".receipt")).read_text())
            args = call["argv"]
            self.assertEqual(args[args.index("--run") + 1], "run_TEST")
            self.assertEqual(
                args[args.index("--worktree") + 1], "current" if key == "notes" else "new-child"
            )
            self.assertIn("No delegation", call["spec"])
            if key == "tests":
                self.assertIn("--base-branch", args)
                self.assertIn("skip", args)
                self.assertIn("tests/team-extra.py", call["spec"])
            else:
                self.assertIn("Read only", call["spec"])
        self.assertFalse(self.team("launch", team, *FLAGS, doc=doc)["results"])
        self.assertFalse(self.team("next", team, *FLAGS)["finish_ready"])
        self.team(
            "done", team, results["owner"]["job"], "--outcome", "accepted", "--input-tokens", "123"
        )
        with self.assertRaisesRegex(ValueError, "active child"):
            self.team("integrate", team, "notes")
        self.assertEqual(self.team("integrate", team, "tests")["dispatch"], "ctx_tests")
        with self.assertRaisesRegex(ValueError, "active child"):
            self.team("integrate", team, "tests")
        proof = dict(
            settled=True, state="succeeded", proof="launch", metrics=dict(input_tokens=321)
        )
        proof["completed"] = min(r["started"] for r in ledger.jobs(self.db, team))
        with patch("dispatch.evidence", return_value=proof):
            self.call("record", "ctx_notes", "--outcome", "accepted", "--quota-used-pct", "1.25")
            with self.assertRaisesRegex(ValueError, "parent tests"):
                self.call("record", "ctx_tests", "--outcome", "accepted")
            self.call("accept", "ctx_tests", "--keep", check=OK)
        self.assertEqual(self.team("next", team, *FLAGS)["ready"], ["approval"])
        review = self.team("launch", team, *FLAGS, doc=doc)["results"]["approval"]
        self.team(
            "done", team, review["job"], "--native-id", "host-review", "--outcome", "accepted"
        )
        out = self.team("finish", team, check=OK)
        self.assertTrue(out["first_pass"])
        self.assertEqual(out["proofs"], {"launch": 2, "reported": 2})
        self.assertEqual(out["integration_n"], 1)
        self.assertEqual(out["attempts"], 4)
        self.assertGreater(out["approval_wait_s"], 0)
        self.assertGreater(out["integration_s"], 0)
        self.assertEqual(len(out["usage"]), 4)
        self.assertEqual(
            [
                u["observed"]["quota_used_pct"]
                for u in out["usage"]
                if "quota_used_pct" in u["observed"]
            ],
            [1.25],
        )
        self.assertNotIn("team-extra.py", str(list(self.db.iterdump())))
        self.assertNotIn("Do not persist", str(list(self.db.iterdump())))

    def test_mixed_failure_exit_code_preserves_success_and_never_resends_unknown(self):
        doc = workload(
            block("broken", via="worker", agent="codex"),
            block("report", via="worker", agent="codex"),
        )
        team = self.start(doc)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = orchestrator.main(["team", "launch", team, "--file", str(self.manifest)])
        self.assertEqual(code, 2)
        results = json.loads(out.getvalue())["results"]
        self.assertTrue(results["broken"]["check_before_retry"])
        self.assertEqual(results["report"]["receipt"]["dispatchId"], "ctx_report")
        state = self.team("next", team)
        self.assertEqual(state["active"]["broken"]["status"], "unknown")
        self.assertFalse(self.team("launch", team, doc=doc)["results"])
        with self.assertRaises(ValueError):
            self.team("replan", team, "--retry", "broken", doc=doc)
        self.call(
            "record", state["active"]["broken"]["id"], "--outcome", "infra", "--confirmed-inactive"
        )
        self.assertIn("explicit_retry", self.team("next", team)["blocked"]["broken"])

    def test_dry_run_local_checks_utf8_size_without_model_or_private_payload(self):
        doc = workload(block(via="ask", role="research", inputs=["README.md"]))
        with patch("verification.qwen") as adapter:
            q = adapter.return_value
            q.ROUTE = self.conf["routes"]["opencode2"]["configured"]
            q.MODEL = "q"
            q.RESERVE = 10
            q.source.return_value = "тайные данные для теста"
            cfg = {"providers": {"litellm": {"models": {"q": {"limit": {"context": 1000}}}}}}
            q.local_config.return_value = cfg
            team = self.start(doc)
            first = self.team("launch", team, "--dry-run", doc=doc)
            self.assertFalse(first["partial"])
            self.assertGreater(
                first["preflight"]["logic"]["bytes"], len(q.source.return_value.encode())
            )
            self.assertNotIn("тайные", str(first))
            cfg["providers"]["litellm"]["models"]["q"]["limit"]["context"] = 40
            second = self.team("launch", team, "--dry-run", doc=doc)
            self.assertTrue(second["partial"])
            q.run_opencode.assert_not_called()
            self.assertFalse(ledger.jobs(self.db, team))

    def test_no_missing_inputs_or_changed_account_on_second_check(self):
        doc = workload(block(via="native", role="research", inputs=["missing-team-input.json"]))
        team = self.start(doc, *FLAGS)
        self.assertTrue(self.team("launch", team, *FLAGS, "--dry-run", doc=doc)["partial"])
        self.assertTrue(self.team("launch", team, *FLAGS, doc=doc)["partial"])
        self.assertFalse(ledger.jobs(self.db, team))
        doc = workload(block(via="worker", agent="codex"))
        team = self.start(doc)
        import copy

        changed = copy.deepcopy(self.snap)
        changed["limits"]["codex"]["account"] = "switched"
        with patch("dispatch.discover", return_value=changed):
            for opts in (["--dry-run"], []):
                receipt = self.team("launch", team, *opts, doc=doc)
                self.assertTrue(receipt["partial"], receipt)
        self.assertFalse(list(self.folder.glob("*.receipt")))
        self.assertFalse(ledger.jobs(self.db, team))

    def test_subscription_still_checked_with_many_cloud_workers(self):
        doc = workload(block(via="worker", agent="codex"))
        team = self.start(doc)
        self.snap["workload"]["reserved"] = [{"agent": "codex"}] * 30
        self.assertEqual(self.team("next", team)["ready"], ["logic"])
        self.snap["limits"]["codex"]["windows"]["weekly"].update(left_pct=0, usable=0)
        self.assertIn("exhausted:weekly", self.team("next", team)["blocked"]["logic"])
        self.assertFalse(self.team("launch", team, doc=doc)["results"])
        self.assertFalse(ledger.jobs(self.db, team))

    def test_full_wave_of_cloud_workers_plus_local_slots_and_native_host(self):
        clouds = [
            block(f"cloud{i}", via="worker", agent=agent, role="research")
            for i, agent in enumerate(["codex", "cursor", "kimi"] * 3)
        ]
        natives = [block(f"native{i}", via="native", role="research") for i in range(7)]
        local = [block(f"local{i}", via="ask", role="research") for i in range(3)]
        doc = workload(*clouds, *natives, *local, external_check=True)
        flags = ("--native-slots", "6")
        model = self.conf["routes"]["opencode2"]["configured"]
        with (
            patch("verification.inspect_local", return_value={"model": model}),
            patch("orchestrator.inspect_local"),
            patch("orchestrator.isolated", return_value=("answer", model, {})),
        ):
            result = self.team("start", *flags, doc=doc)
            self.assertEqual(result["plan"]["peak_parallel"], 17)
            self.assertEqual(result["plan"]["peak_local"], 2)
            team = result["team"]
            preview = self.team("next", team, *flags)
            self.assertIsNone(preview["remaining_slots"]["workers"])
            self.assertEqual(len(preview["ready"]), 17)
            self.assertIn("local_capacity", preview["blocked"]["local2"])
            self.assertIn("native_unavailable", preview["blocked"]["native6"])
            launched = self.team("launch", team, *flags, doc=doc)
        self.assertFalse(launched["partial"], launched)
        self.assertEqual(len(launched["results"]), 17)
        self.assertEqual(len(list(self.folder.glob("*.receipt"))), 9)
        self.assertEqual(sum(row["mode"] == "native" for row in ledger.jobs(self.db, team)), 6)
        self.assertEqual(sum(row["mode"] == "isolated" for row in ledger.jobs(self.db, team)), 2)
