import json
import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch
from unittest import TestCase

from tests.test_analytics import State
import acceptance
import dispatch
import experience
import orchestrator
import verification


class Files(TestCase):
    def test_unsafe(self):
        for name in (".", "../private", ".env.test", ".git/config", "/absolute", "x.key", "a\nb"):
            with self.subTest(path=name), self.assertRaises(ValueError):
                dispatch.paths([name])
        with self.assertRaises(ValueError):
            dispatch.paths(["A", "a"])

    def test_relative_path(self):
        self.assertEqual(dispatch.paths(["tests/test_runtime.py"]), ["tests/test_runtime.py"])

    def test_dangling_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp).resolve() / "link"
            p.symlink_to(p.parent / "missing")
            with self.assertRaises(ValueError):
                acceptance.snapshot(p)

    def test_outside_targets(self):
        with patch("acceptance.changes", return_value=(set(), {"ignored.log"})):
            with self.assertRaises(ValueError):
                acceptance.integrated(Path.cwd(), {"targets": ["test.py"]})

    def test_copy_not_integrated(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("acceptance.changes", return_value=(set(), {"unique"})),
        ):
            root = Path(tmp).resolve()
            (root / "unique").write_text("hello")
            with self.assertRaisesRegex(ValueError, "перенесены"):
                acceptance.integrated(root, {"targets": ["unique"]})

    def test_refuse_foreign_identity(self):
        with self.assertRaises(ValueError):
            acceptance.validate_tree(
                {"parent": "different"}, {"identity": {"key": "mine"}}, {"lineage": {}, "path": "/tmp"}
            )

    def test_no_cleanup_failed_test(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("acceptance.coordinator", return_value="owner"),
            patch("acceptance.record_path", return_value=Path(tmp) / "receipt") as p,
            patch("acceptance.inspect", return_value=(tmp, (set(), {}))),
            patch("acceptance.orca") as orca,
        ):
            p.return_value.write_text(
                json.dumps(dict(dispatch="ctx_id", owner=acceptance.digest("owner")))
            )
            with self.assertRaisesRegex(ValueError, "Parent check failed"):
                acceptance.accept("ctx_id", ["/usr/bin/false"])
            self.assertTrue(p.return_value.exists())
            orca.assert_not_called()


class Dispatch(State):
    def setUp(self):
        super().setUp()
        self.user = orchestrator.parser().parse_args(
            ["dispatch", "--agent", "codex", "--model", "m", "--read-only", "Read"]
        )
        self.parent = {"path": str(Path.cwd()), "identity": {"executionHostId": "local"}}
        self.snap = {
            "installed": ["codex"],
            "limits": {
                "codex": {"status": "ok", "windows": {"weekly": {"left_pct": 50, "fresh": True}}}
            },
            "models": {"codex": [{"id": "m", "efforts": ["low"]}]},
        }

    def test_calibration_targets_tree_by_id_and_uses_verified_default(self):
        self.user.kind = "calibration"
        self.user.agent = "kimi"
        self.user.model = self.conf["routes"]["kimi"]["configured"]
        self.parent["id"] = "repo::/clean"
        self.snap.update(installed=["kimi"], kimi_default_ok=True)
        self.snap["limits"]["kimi"] = dict(
            status="ok", windows={k: dict(left_pct=50, fresh=True) for k in ("monthly", "session")}
        )
        with (
            patch("dispatch.guard_worker"),
            patch("dispatch.orca", return_value={"worktree": self.parent}),
        ):
            _, choice, cmd, *_ = dispatch.build(self.user, self.conf, self.snap, "blind")
        self.assertTrue(choice["allowed"])
        self.assertEqual(cmd[cmd.index("--worktree") + 1], "id:repo::/clean")
        self.assertNotIn("--model", cmd)
        self.assertNotIn("--effort", cmd)

    def test_unverified_kimi_cannot_be_accepted(self):
        job = self.reserve(agent="kimi")
        experience.update(self.db, job, "active", dispatch="ctx_k")
        with patch(
            "dispatch.evidence", return_value=dict(settled=True, state="succeeded", proof="launch")
        ):
            with self.assertRaisesRegex(ValueError, "Unverified"):
                dispatch.assess(self.db, job, "accepted")
        self.assertEqual(experience.lookup(self.db, job)["status"], "active")

    def test_long_brieffile_is_opt_in_and_calibration_only(self):
        self.parent["id"] = "repo::/clean"
        self.user.spec_file = Path("audit.md")
        with (
            patch("dispatch.guard_worker"),
            patch("dispatch.orca", return_value={"worktree": self.parent}),
        ):

            def check(body):
                return dispatch.build(self.user, self.conf, self.snap, body)

            with self.assertRaises(ValueError):
                check("a" * 96001)
            self.user.long_context = True
            with self.assertRaises(ValueError):
                check("a" * 96001)
            self.user.kind = "calibration"
            self.assertTrue(check("a" * 983040)[1]["allowed"])
            with self.assertRaises(ValueError):
                check("я" * 491521)
            self.user.target = ["file.py"]
            self.user.read_only = False
            with self.assertRaises(ValueError):
                check("a" * 96001)

    def test_recursion(self):
        session = os.environ["ORCA_AGENT_SESSION_ID"]
        data = {"workers": [{"resource": {"endpointIncarnation": "structured:" + session}}]}
        with (
            patch("dispatch.orca", return_value=data),
            self.assertRaisesRegex(ValueError, "cannot delegate"),
        ):
            dispatch.guard_worker()

    def test_no_substitute_for_unlisted(self):
        self.user.model = "invented"
        with (
            patch("dispatch.guard_worker"),
            patch("dispatch.orca", return_value={"worktree": self.parent}),
        ):
            choice = dispatch.build(self.user, self.conf, self.snap, "read")[1]
        self.assertFalse(choice["allowed"])

    def test_no_start_during_preview(self):
        self.user.dry_run = True
        with (
            patch("dispatch.guard_worker"),
            patch("dispatch.orca", return_value={"worktree": self.parent}),
            patch("dispatch.discover", return_value=self.snap),
            patch("dispatch.subprocess.run") as run,
        ):
            result = dispatch.start(self.user, self.db, self.conf, "sensitive task")
        run.assert_not_called()
        self.assertNotIn("sensitive task", str(result))
        self.assertFalse(experience.running(self.db))

    def test_missing_receipt(self):
        with (
            patch(
                "dispatch.build",
                return_value=(
                    self.parent,
                    {"allowed": True, "model": "m", "blockers": [], "billing": "subscription"},
                    ["orca"],
                    "opaque prompt",
                    None,
                    [],
                    [],
                ),
            ),
            patch("dispatch.discover", return_value=self.snap),
            patch(
                "dispatch.subprocess.run",
                return_value=subprocess.CompletedProcess([], 1, "not json", ""),
            ) as run,
            patch("experience.project", return_value="fixture"),
        ):
            with self.assertRaisesRegex(ValueError, "Unknown start"):
                dispatch.start(self.user, self.db, self.conf, "x")
            run.assert_called_once()
        self.assertEqual(experience.running(self.db)[0]["status"], "unknown")
        self.assertNotIn("opaque prompt", repr(list(self.db.iterdump())))

    def test_conflicting_task_spec(self):
        self.user.planned = "task_x"
        with (
            patch("dispatch.guard_worker"),
            patch("dispatch.orca", return_value={"worktree": self.parent}),
            patch("dispatch.ready", return_value=[dict(id="task_x", spec="different")]),
            self.assertRaises(ValueError),
        ):
            dispatch.build(self.user, self.conf, self.snap, "original")

    def test_different_model_blocks_acceptance(self):
        job = self.reserve()
        experience.update(self.db, job, "active", dispatch="ctx_x")
        with (
            patch(
                "dispatch.evidence",
                return_value=dict(state="succeeded", settled=True, proof="mismatch"),
            ),
            self.assertRaisesRegex(ValueError, "Different model"),
        ):
            dispatch.assess(self.db, job, "accepted")

    def test_open_attempt_not_free(self):
        job = self.reserve()
        experience.update(self.db, job, "active", dispatch="ctx_x")
        with (
            patch("dispatch.evidence", return_value=dict(state="ready", settled=False)),
            self.assertRaises(ValueError),
        ):
            dispatch.assess(self.db, job, "infra")
        self.assertEqual(len(experience.running(self.db)), 1)


class Proof(TestCase):
    def test_latency_excludes_reasoning(self):
        data = {
            "dispatchId": "ctx",
            "transcript": {
                "messages": [
                    {"timestamp": 1000, "role": "user"},
                    {"timestamp": 1500, "role": "reasoning"},
                    {"timestamp": 3000, "role": "assistant"},
                ]
            },
        }
        with patch("verification.orca", return_value=data):
            self.assertEqual(verification.response_latency("ctx"), {"first_s": 2})
            self.assertEqual(verification.response_latency("other"), {})
            data["transcript"]["messages"].pop(0)
            self.assertEqual(verification.response_latency("ctx"), {})

    def test_codex(self):
        data = dict(
            worker=dict(
                dispatchId="ctx_x",
                worktreeId="w",
                startOptions={"agent": "codex", "launch": {"effective": {"model": "wanted"}}},
                state="succeeded",
                stage="settled",
            ),
            dispatch=dict(id="ctx_x", runId="r", taskId="t"),
            terminalResource={"endpointIncarnation": "structured:id"},
        )
        with (
            patch("verification.orca", return_value=data),
            patch("verification.native", return_value="thread"),
            patch("verification.codex_usage", return_value=({"actual"}, {})),
        ):
            self.assertEqual(verification.evidence("ctx_x", "codex", "wanted")["proof"], "mismatch")
        with (
            patch("verification.orca", return_value=data),
            patch("verification.native", side_effect=KeyError),
        ):
            self.assertEqual(verification.evidence("ctx_x", "codex", "wanted")["proof"], "launch")

    def test_kimi_usage_needs_completed_main_calls_and_matching_steps(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("verification.Path.home", return_value=Path(tmp)),
        ):
            native = "session_" + "a" * 36
            root = Path(tmp) / ".kimi-code/sessions/work" / native
            wire = root / "agents/main/wire.jsonl"
            wire.parent.mkdir(parents=True)
            state = root / "state.json"
            state.write_text(json.dumps({"id": native}))
            model = "kimi-code/k3.1-pro-highspeed"
            call = dict(
                agentId="main",
                type="usage.record",
                usageScope="turn",
                model=model,
                usage=dict(inputOther=10, inputCacheRead=5, inputCacheCreation=2, output=8),
            )
            end = dict(
                agentId="main",
                type="turn.ended",
                reason="completed",
                replyModel={"model": "k3.1-pro-highspeed"},
                modelSteps=[{"model": "k3.1-pro-highspeed"}],
            )

            def read(*events):
                wire.write_text("\n".join(map(json.dumps, events)))
                return verification.kimi_usage(native)

            with self.assertRaises(ValueError):
                read(dict(call, type="profile.bind"), end)
            with self.assertRaises(ValueError):
                read(call, dict(end, reason="cancelled"))
            models, metrics = read(call, dict(call, agentId="other"), call, end)
            self.assertEqual(models, {model})
            self.assertEqual(
                metrics,
                dict(
                    input_tokens=34,
                    cache_tokens=10,
                    output_tokens=16,
                    first_input_tokens=17,
                    peak_input_tokens=17,
                ),
            )
            models, _ = read(call, dict(end, modelSteps=[{"model": "other"}]))
            self.assertEqual(models, {model, "kimi-code/other"})
            state.write_text('{"id": "foreign"}')
            with self.assertRaises(ValueError):
                read(call, end)

    def test_rollout_token_metrics(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"CODEX_HOME": tmp}):
            folder = Path(tmp) / "sessions/2026/10/12"
            folder.mkdir(parents=True)
            native = "a" * 36
            (folder / ("rollout-test-" + native + ".jsonl")).write_text(
                '{"type":"turn_context","payload":{"model":"test"}}\n'
                '{"type":"event_msg","payload":{"type":"token_count","info":{"total_token_usage":{"input_tokens":123,"output_tokens":77,"cached_input_tokens":100}}}}\n'
            )
            models, tokens = verification.codex_usage(native)
            self.assertEqual(models, {"test"})
            self.assertEqual(tokens["cache_tokens"], 100)
            self.assertNotIn("peak_input_tokens", tokens)
            path = next(folder.glob("*.jsonl"))
            path.write_text(path.read_text().replace(',"cached_input_tokens":100', ''))
            _, tokens = verification.codex_usage(native)
            self.assertNotIn("cache_tokens", tokens)

    def test_opencode_token_timing(self):
        calls = [
            dict(
                tokens=dict(input=900, output=0, reasoning=300, cache={"read": 50}),
                time=dict(created=400, firstToken=2000, streamed=3000, completed=3500),
            ),
            dict(
                tokens=dict(input=20, output=40, reasoning=40, cache={"read": 990, "write": 10}),
                time=dict(created=5000, firstToken=5200, streamed=6200, completed=8000),
            ),
        ]
        self.assertEqual(
            verification.opencode_usage(calls),
            dict(
                input_tokens=920,
                output_tokens=40,
                reasoning_tokens=340,
                first_token_s=1.6,
                first_input_tokens=950,
                peak_input_tokens=1020,
                stream_s=2.0,
                stream_tokens=380,
                stream_tps=190.0,
            ),
        )
        calls[0]["time"]["streamed"] = 1000
        del calls[1]["tokens"]["reasoning"]
        self.assertNotIn("stream_tps", verification.opencode_usage(calls))
        self.assertEqual(verification.opencode_usage([{}]), {})
