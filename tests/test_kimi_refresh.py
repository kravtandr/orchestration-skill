"""Refresh metadata only, with no prompt, credentials, login flow or billing overrides."""

import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from tests.test_analytics import State
from tests.test_recommend_policy import make_snap
import orchestrator


class Refresh(State):
    def setUp(self):
        super().setUp()
        self.expired = make_snap()
        self.expired["limits"]["kimi"].update(status="error", issue="kimi_session_expired")
        for w in self.expired["limits"]["kimi"]["windows"].values():
            w["fresh"] = False
        self.args = ["inspect", "--agent", "kimi", "--refresh"]

    def inspect(self):
        args = orchestrator.parser().parse_args(self.args)
        return orchestrator.run(args, self.db, self.conf, [])

    def test_reread_confirms_both_windows(self):
        with (
            patch("discovery.discover", side_effect=[self.expired, make_snap()]) as read,
            patch(
                "discovery.subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, b"SECRET", b"SECRET"),
            ) as run,
        ):
            out = self.inspect()
        self.assertTrue(out["allowed"])
        self.assertNotIn("SECRET", json.dumps(out))
        self.assertEqual(out["refresh"], "reread")
        self.assertEqual(read.call_count, 2)
        run.assert_called_once()
        self.assertEqual(
            run.call_args.args[0], [str(Path.home() / ".kimi-code/bin/kimi"), "provider", "list"]
        )
        for stream in ("stdin", "stdout", "stderr"):
            self.assertEqual(run.call_args.kwargs[stream], subprocess.DEVNULL)
        self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())

    def test_successful_client_never_overrides_stale_or_exhausted_limit(self):
        exhausted = make_snap()
        exhausted["limits"]["kimi"]["windows"]["session"]["left_pct"] = 0
        for result in (self.expired, exhausted):
            with (
                patch("discovery.discover", side_effect=[self.expired, result]),
                patch("discovery.subprocess.run", return_value=subprocess.CompletedProcess([], 0)),
            ):
                self.assertFalse(self.inspect()["allowed"])

    def test_never_tries_login_or_paid_fallback_after_client_failure(self):
        for fail in (FileNotFoundError(), subprocess.TimeoutExpired(["kimi"], 10)):
            with (
                patch("discovery.discover", return_value=self.expired) as read,
                patch("discovery.subprocess.run", side_effect=fail) as run,
            ):
                result = self.inspect()
                self.assertFalse(result["allowed"])
                self.assertEqual(result["refresh"], "client_unavailable")
                run.assert_called_once()
                read.assert_called_once()

    def test_skip_healthy_mismatched_and_local_only(self):
        for snap, local, why in [
            (make_snap(), False, "not_needed"),
            (self.expired, True, "not_eligible"),
            (dict(self.expired, kimi_default_ok=False), False, "not_eligible"),
        ]:
            self.conf["local_only"] = local
            with (
                patch("discovery.discover", return_value=snap),
                patch("discovery.subprocess.run") as run,
            ):
                self.assertEqual(self.inspect()["refresh"], why)
                run.assert_not_called()

    def test_no_overrides_or_other_providers(self):
        for args in (
            ["codex", "--refresh"],
            ["kimi", "--refresh", "--uncertain"],
            ["kimi", "--refresh", "--paid"],
            ["opencode2", "--refresh", "--isolated"],
        ):
            self.args = ["inspect", "--agent", *args]
            with self.assertRaisesRegex(ValueError, "without overrides"):
                self.inspect()
