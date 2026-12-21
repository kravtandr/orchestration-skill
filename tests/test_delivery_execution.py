"""Actual subprocess guards, child receipts and advisory signals. No live service calls."""

import json
from pathlib import Path
import shutil
import sys
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.test_team_flow import TeamFixture, block, workload
import acceptance
import dispatch
import experience
import team_history
import teams
import verification

OK = [sys.executable, "-B", "-c", "pass"]
PROJECT = Path(__file__).resolve().parents[1]


class ParentChecks(TeamFixture):
    def approved(self, **opts):
        source = workload(block(via="coordinator"), **opts)
        team = self.start(source)
        receipt = self.team("launch", team, doc=source)["results"]["logic"]
        self.team("done", team, receipt["job"], "--outcome", "accepted")
        return team

    def test_required_guards_precede_the_final_suite_and_are_private(self):
        tid = self.approved(guard_count=2)
        log = Path(self.tmp_folder()) / "SENSITIVE PATH"

        def step(value):
            return [
                sys.executable,
                "-B",
                "-c",
                "import sys; open(sys.argv[1],'a').write(sys.argv[2])",
                str(log),
                value,
            ]

        with self.assertRaisesRegex(ValueError, "Missing required"):
            self.team("finish", tid, "--guard", json.dumps(step("early")), check=step("suite"))
        self.assertFalse(log.exists())
        self.assertEqual(self.team("next", tid)["guard_count"], 2)
        args = ["--guard", json.dumps(step("$HOME")), "--guard", json.dumps(step("!"))]
        data = self.team("finish", tid, *args, check=step("suite"))
        self.assertEqual(log.read_text(), "$HOME!suite")
        self.assertTrue(data["first_pass"])
        self.assertEqual(data["last_guards"], {"requested": 2, "passed": 2})
        self.assertEqual(data["estimate_error_s"], round(data["wall_s"] - 70, 3))
        self.assertEqual(data["last_guards"], self.team("stats", tid)["last_guards"])
        self.assertNotIn("SENSITIVE PATH", str(list(self.db.iterdump())))
        self.assertNotIn("$HOME", str(data))

    def test_invalid_commands_do_not_leave_checking_state(self):
        tid = self.approved()
        for cmd in [
            "",
            "{}",
            "[]",
            "[true]",
            '[" "]',
            '["a",5]',
            '["a","\\u0000"]',
            json.dumps(OK),
        ]:
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                self.team("finish", tid, "--guard", cmd, check=OK)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            teams.guard_commands([json.dumps(OK)] * 2)
        self.assertTrue(self.team("next", tid)["finish_ready"])
        self.assertTrue(self.team("finish", tid, check=OK)["first_pass"])

    def test_guard_failure_and_missing_executable_reopen_team(self):
        tid = self.approved(guard_count=1)
        final = Path(self.tmp_folder()) / "should not run"
        check = [sys.executable, "-B", "-c", f"open({str(final)!r},'w').close()"]
        fail = [sys.executable, "-B", "-c", "raise SystemExit(7)"]
        for value, error in ((fail, ValueError), (["/no-such-program-test"], OSError)):
            with self.assertRaises(error):
                self.team("finish", tid, "--guard", json.dumps(value), check=check)
            self.assertTrue(self.team("next", tid)["finish_ready"])
            self.assertFalse(final.exists())
        result = self.team("finish", tid, "--guard", json.dumps(OK), check=check)
        self.assertTrue(final.exists())
        self.assertFalse(result["first_pass"])
        self.assertEqual(result["checks"], 3)

    def test_real_precision_regression_from_the_archived_cli(self):
        # All four original test suites missed the raw Markdown precision loss.
        study = PROJECT / "study/parallelism"
        source = Path(self.tmp_folder()) / "contract"
        shutil.copytree(study / "four", source)
        shutil.copyfile(study / "initial/four/compare.py", source / "compare.py")
        guard = [sys.executable, "-B", str(study / "check.py"), str(source), "report"]
        tid = self.approved(guard_count=1)

        failures = []

        def silent(argv, **kwargs):
            result = subprocess.run(argv, capture_output=True, text=True)
            if result.returncode:
                failures.append(result.stderr)
            return result

        with patch("teams.subprocess", SimpleNamespace(run=silent)):
            with self.assertRaisesRegex(ValueError, "Guard 1 failed"):
                self.team("finish", tid, "--guard", json.dumps(guard), check=OK)
            self.assertEqual(len(failures), 1)
            self.assertIn("FAIL: test_markdown", failures[0])
            self.assertIn("FAILED (failures=1)", failures[0])
            shutil.copyfile(study / "four/compare.py", source / "compare.py")
            data = self.team("finish", tid, "--guard", json.dumps(guard), check=OK)
        self.assertEqual(data["checks"], 2)
        self.assertEqual(data["status"], "accepted")
        self.assertFalse(data["first_pass"])


class Checkpoints(TeamFixture):
    def test_prompt_is_scoped_to_local_edits_and_not_calibration(self):
        dispatch.orca.return_value["worktree"]["id"] = "fixture"
        for agent, readonly, kind, expected in (
            ("opencode2", False, "tests", True),
            ("opencode2", False, "implementation", True),
            ("opencode2", True, "review", False),
            ("opencode2", True, "calibration", False),
            ("opencode2", False, "calibration", False),
            ("codex", False, "tests", False),
        ):
            args = ["dispatch", "--agent", agent, "--kind", kind]
            args.extend(["--read-only"] if readonly else ["--target", "new_task.py"])
            if agent == "codex":
                args.extend(["--model", "gpt-6.3-astra", "--effort", "medium"])
            model = self.conf["routes"]["opencode2"]["configured"]
            chat = Mock()
            with (
                patch("dispatch.qwen", return_value=SimpleNamespace(ROUTE=model, ENDPOINT="local")),
                patch.dict(sys.modules, {"orca_chat": chat}),
            ):
                plan = dispatch.build(
                    self.cli.parse_args(args), self.conf, self.snap, "original brief"
                )
            self.assertEqual(dispatch.QWEN_CHECKPOINTS in plan[3], expected)
            self.assertTrue(plan[3].endswith("original brief"))
            self.assertIn("No delegation", plan[3])
            if expected:
                self.assertLess(
                    plan[3].index("Verify git"), plan[3].index(dispatch.QWEN_CHECKPOINTS)
                )

    def test_open_dispatch_reports_visible_diffs_without_retry_or_file_contents(self):
        root = Path(self.tmp_folder()) / "work"
        root.mkdir()

        def git(*args):
            return acceptance.git("-C", root, *args)

        git("init", "-b", "main")
        (root / "tracked").write_text("initial")
        git("add", "tracked")
        git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-m",
            "fixture",
        )
        ref = "ctx_progress"
        targets = ["tracked", "private-output"]
        job = experience.reserve(
            self.db,
            self.conf,
            "opencode2",
            "m",
            None,
            "tests",
            "python",
            "bounded",
            "child",
            paths=targets,
        )
        experience.update(self.db, job, "active", dispatch=ref)
        identity = dict(run="r", task="t", workspace="w")
        proof = dict(identity, settled=False, state="active")
        record = dict(
            identity,
            identity="i",
            agent="opencode2",
            targets=targets,
            base=git("rev-parse", "HEAD"),
        )
        with (
            patch("dispatch.evidence", side_effect=lambda *a: dict(proof)),
            patch("acceptance.receipt", return_value=(None, record)),
            patch("acceptance.orca", return_value={"worktree": {}}),
            patch("acceptance.validate_tree", return_value=root),
            patch("dispatch.start") as start,
        ):
            before = self.call("verify", ref)["progress"]
            self.assertEqual(before["state"], "no_changes_visible")
            (root / "tracked").write_text("SECRET_PRIVATE_CONTENT")
            (root / "private-output").write_text("SECRET_PRIVATE_CONTENT")
            (root / "other").write_text("unrelated")
            git("add", "tracked")
            after = self.call("verify", ref)["progress"]
            self.assertEqual(after["changed_targets"], 2)
            self.assertEqual(after["target_count"], 2)
            self.assertFalse(after["retry"])
            self.assertNotIn("private-output", json.dumps(after))
            self.assertNotIn("SECRET_PRIVATE_CONTENT", json.dumps(after))
            for patch_data in (
                dict(run="wrong"),
                dict(targets=["other"]),
                dict(workspace="another"),
            ):
                with patch.dict(record, patch_data):
                    self.assertEqual(self.call("verify", ref)["progress"]["state"], "unknown")
            proof["settled"] = True
            self.assertNotIn("progress", self.call("verify", ref))
            start.assert_not_called()
        self.assertEqual(experience.lookup(self.db, ref)["status"], "active")

    def test_past_estimate_uses_route_duration_and_keeps_the_dispatch(self):
        raw = workload(
            block(
                via="child",
                agent="opencode2",
                targets=["local-job.py"],
                estimates_s={"opencode2": 90},
            )
        )
        tid = self.start(raw)
        run = team_history.load(self.db, tid)
        job = experience.reserve(
            self.db,
            self.conf,
            "opencode2",
            self.conf["routes"]["opencode2"]["configured"],
            None,
            "implementation",
            "python",
            "bounded",
            "child",
            paths=["local-job.py"],
            route=self.conf["routes"]["opencode2"],
            team_claim=team_history.claim(run, "logic"),
        )
        experience.update(self.db, job, "active", dispatch="ctx_a")
        started = experience.lookup(self.db, job)["started"]
        with patch("teams.time.time", return_value=started + 80):
            current = self.team("next", tid)["active"]["logic"]
            self.assertFalse(current.get("past_estimate"))
            self.assertEqual(current["planned_s"], 95)
        with patch("teams.time.time", return_value=started + 96):
            current = self.team("next", tid)["active"]["logic"]
            self.assertTrue(current["past_estimate"])
            self.assertEqual(current["dispatch"], "ctx_a")
            self.assertEqual(current["next_action"], "inspect_existing_dispatch_and_saved_targets")
            self.assertFalse(self.team("next", tid)["ready"])

    def test_stream_length_does_not_override_a_successful_continuation(self):
        data = dict(
            worker=dict(
                dispatchId="ctx_test",
                worktreeId="w",
                startOptions=dict(agent="opencode2"),
                state="succeeded",
                stage="settled",
            ),
            dispatch=dict(id="ctx_test", runId="r", taskId="t"),
            terminalResource={"endpointIncarnation": "structured:id"},
        )
        messages = [
            dict(type="assistant", model=dict(providerID="local", id="m"), finish=reason)
            for reason in ("length", "max_tokens", "stop")
        ]
        export = dict(info=dict(id="session"), messages=messages)
        with (
            patch("verification.orca", return_value=data),
            patch("verification.native", return_value="session"),
            patch("verification.subprocess.check_output", return_value=json.dumps(export)),
        ):
            proof = verification.evidence("ctx_test", "opencode2", "local/m")
        self.assertEqual(proof["output_limit_events"], 2)
        self.assertTrue(proof["settled"])
        self.assertEqual(proof["proof"], "verified")
        self.assertEqual(proof["state"], "succeeded")
