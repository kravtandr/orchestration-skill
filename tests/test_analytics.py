import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import discovery
import experience
import settings
from forecast import forecast


class State(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(
            os.environ, {"ADAPTIVE_HOME": tmp.name, "ORCA_AGENT_SESSION_ID": "test-session"}
        )
        env.start()
        self.addCleanup(env.stop)
        self.db = experience.connect()
        self.addCleanup(self.db.close)
        self.conf = settings.config()

    def reserve(self, paths=(), inputs=(), agent="codex"):
        return experience.reserve(
            self.db,
            self.conf,
            agent,
            "model",
            "medium",
            "tests",
            "python",
            "bounded",
            "worker",
            paths,
            inputs,
        )


class ForecastTest(TestCase):
    def test_empty(self):
        f = forecast([], 100, 86500, 43, 12)
        self.assertEqual(f["budget_per_day"], 31)
        self.assertEqual(f["risk"], "unknown")
        self.assertIsNone(f["burn_per_day"])

    def test_reset_invalid_and_future(self):
        series = [(0, 96), (7200, 5), (7200, 5), (14400, 10), (30000, 100), (15000, float("nan"))]
        f = forecast(series, 16000, 16000 + 86400 * 2, 90, 10)
        self.assertEqual((f["n"], f["burn_per_day"], f["risk"]), (2, 60, "fast"))
        self.assertEqual(f["days_to_reserve"], 1.333)

    def test_too_short(self):
        self.assertIsNone(forecast([(0, 1), (3599, 40)], 3599, 5000, 60, 0)["burn_per_day"])

    def test_reserve_advisory(self):
        self.assertEqual(forecast([], 0, 60, 2, 10)["risk"], "reserve")

    def test_zero_and_expired(self):
        self.assertEqual(forecast([(0, 10), (3600, 10)], 3600, 4000, 90, 1)["risk"], "safe")
        self.assertEqual(forecast([(0, 10), (3600, 90)], 3600, 3599, 10, 1)["risk"], "unknown")


class Resources(State):
    def limits(self, used=5, age=0, status="ok", account="opaque", now=100000):
        raw = {
            "codex": {"systemDefault": {"providerAccountId": account, "email": "private@example.com"}},
            "rateLimits": {
                "codex": {
                    "provider": "codex",
                    "status": status,
                    "updatedAt": 1000 * (now - age),
                    "weekly": {"usedPercent": used, "resetsAt": 200000000},
                    "error": "private",
                }
            },
        }
        return discovery.limits(self.db, self.conf, raw, now)

    def snapshot(self, **kwargs):
        limits = self.limits(**kwargs)
        limits["cursor"] = {
            "status": "ok",
            "windows": {"Cursor Models": {"fresh": True, "left_pct": 98}},
        }
        return dict(
            installed=["codex", "cursor", "kimi", "opencode2", "dsh"],
            kimi_default_ok=True,
            limits=limits,
            models={
                "cursor": [dict(id=k, efforts=[]) for k in ("composer-2.5", "default", "other")],
                "codex": [dict(id="alpha", efforts=["low"])],
            },
            local=dict(configured=True, adapter=True, cli=True),
        )

    def test_baselines_are_direct_and_distinguish_context_sources(self):
        rows = settings.baselines(["kimi", "opencode2", "codex", "cursor"])
        model = self.conf["routes"]["kimi"]["configured"]
        kimi = rows["kimi/" + model]
        self.assertEqual(kimi["context_basis"], "config")
        self.assertEqual(kimi["n"] * kimi["cases"], kimi["total"])
        self.assertEqual(rows["cursor/composer-2.5"]["context_basis"], "reference")
        codex = settings.card("codex", "gpt-6.3-astra")
        direct = next(r for r in codex["calibration"]["results"] if r["strategy"] == "frontier")
        self.assertEqual(rows["codex/gpt-6.3-astra"]["median_s"], direct["median_s"])
        self.assertFalse(settings.baselines(["unknown"]))

    def test_private_and_account_segmentation(self):
        self.limits()
        r = self.limits(8, now=110000)
        self.assertEqual(r["codex"]["windows"]["weekly"]["n"], 2)
        self.assertEqual(
            self.limits(8, account="other", now=110000)["codex"]["windows"]["weekly"]["n"], 1
        )
        self.assertNotIn("opaque", json.dumps(r))
        self.assertNotIn("private", json.dumps(r))
        self.assertNotIn("private", repr(list(self.db.iterdump())))

    def test_status_and_cache_age(self):
        for options in ({"age": 901}, {"status": "error"}, {"age": -300}):
            s = self.snapshot(**options)
            self.assertFalse(s["limits"]["codex"]["windows"]["weekly"]["fresh"])
            self.assertFalse(discovery.route(self.conf, s, "codex", "alpha")["allowed"])

    def test_unknown_vs_exhausted(self):
        self.conf["allow_unverified"] = True
        self.assertFalse(
            discovery.route(self.conf, self.snapshot(used=100), "codex", "alpha", uncertain=True)[
                "allowed"
            ]
        )
        self.assertFalse(discovery.route(self.conf, self.snapshot(), "kimi")["allowed"])
        self.assertTrue(discovery.route(self.conf, self.snapshot(), "kimi", uncertain=True)["allowed"])

    def test_kimi_profile_requires_managed_subscription(self):
        model = self.conf["routes"]["kimi"]["configured"]
        folder = Path(os.environ["ADAPTIVE_HOME"])
        path = folder / ".kimi-code/config.toml"
        path.parent.mkdir()
        config = f"""
default_model = "{model}"
[models."{model}"]
model = "k3.1-pro-highspeed"
provider = "managed:kimi-code"
[providers."managed:kimi-code"]
type = "kimi"
base_url = "https://api.kimi.ai/coding/v1"
oauth = {{key = "example"}}
"""
        with patch("discovery.Path.home", return_value=folder), patch.dict(os.environ, {}, clear=True):
            self.assertFalse(discovery.kimi_default_matches(model))
            path.write_text(config)
            self.assertTrue(discovery.kimi_default_matches(model))
            with patch.dict(os.environ, {"KIMI_API_KEY": "test-only"}):
                self.assertFalse(discovery.kimi_default_matches(model))
            for invalid in (
                "broken TOML",
                config.replace(model, "other", 1),
                config.replace("coding/v1", "v1"),
                config + 'api_key = "example"',
                config.replace('key = "example"', ""),
                config.replace('model = "k3.1', 'model = "k3.0'),
            ):
                path.write_text(invalid)
                self.assertFalse(discovery.kimi_default_matches(model))

    def test_kimi_no_silent_fallback_or_effort(self):
        snap = self.snapshot()
        snap["limits"]["kimi"] = dict(
            status="ok", windows={k: dict(left_pct=50, fresh=True) for k in ("monthly", "session")}
        )

        def route(*args):
            return discovery.route(self.conf, snap, "kimi", *args)

        model = self.conf["routes"]["kimi"]["configured"]
        self.assertTrue(route()["allowed"])
        self.assertEqual(route()["model"], "kimi-code/k3.1-pro-highspeed")
        self.assertIn("quota_multiplier:2x", route(model)["warnings"])
        self.assertIn("kimi_default_mismatch", route("other")["blockers"])
        self.assertIn("unsupported_effort", route(model, "high")["blockers"])
        del snap["limits"]["kimi"]["windows"]["monthly"]
        self.assertIn("missing_window:monthly", route()["warnings"])
        self.assertFalse(route()["allowed"])
        snap["kimi_default_ok"] = False
        self.conf["allow_unverified"] = True
        self.assertIn("kimi_subscription_default_unconfirmed", route(model, None, True)["blockers"])

    def test_cursor_separate_pool(self):
        s = self.snapshot()
        self.assertTrue(discovery.route(self.conf, s, "cursor", "composer-2.5")["allowed"])
        for model in ("other", "default", None):
            self.assertFalse(discovery.route(self.conf, s, "cursor", model)["allowed"])

    def test_payment_needs_both(self):
        s = self.snapshot()
        s["limits"]["deepseek"] = {"status": "ok", "prepaid_available": True}
        self.assertFalse(discovery.route(self.conf, s, "dsh", paid=True)["allowed"])
        self.conf["allow_metered"] = True
        self.assertFalse(discovery.route(self.conf, s, "dsh")["allowed"])
        self.assertTrue(discovery.route(self.conf, s, "dsh", paid=True)["allowed"])

    def test_effort_and_unknown_model(self):
        for model, effort in (("alpha", "high"), ("beta", "low"), (None, "low")):
            self.assertFalse(
                discovery.route(self.conf, self.snapshot(), "codex", model, effort)["allowed"]
            )

    def test_local_only(self):
        self.conf["local_only"] = True
        self.assertTrue(discovery.route(self.conf, self.snapshot(), "opencode2")["allowed"])
        self.assertFalse(
            discovery.route(self.conf, self.snapshot(), "cursor", "composer-2.5")["allowed"]
        )
        self.conf["worker_blocks"] = {"opencode2": "auth"}
        self.assertFalse(discovery.route(self.conf, self.snapshot(), "opencode2")["allowed"])

    def test_telemetry_staleness(self):
        path = settings.home() / "gpu.json"
        path.write_text('{"ts":1000,"gpu_pct":51,"queue":3}')
        self.conf["telemetry_file"] = str(path)
        self.assertEqual(discovery.local_state(self.conf, 1020)["queue"], 3)
        self.assertIsNone(discovery.local_state(self.conf, 1061)["queue"])

    def test_invalid_override_fails_closed(self):
        (settings.home() / "preferences.json").write_text('{"allow_metered":"false"}')
        with self.assertRaises(ValueError):
            settings.config()


class History(State):
    def test_real_tasks_and_calibration_stay_separate(self):
        for language, size in (("python", "small"), ("python", "large"), ("typescript", "large")):
            job = experience.reserve(
                self.db, self.conf, "codex", "m", None, "calibration", language, size, "worker"
            )
            experience.update(self.db, job, "accepted")
        experience.update(self.db, self.reserve(), "reworked")
        recent = experience.recent(self.db, kind=None)
        self.assertEqual([r["kind"] for r in recent], ["tests"])
        self.assertEqual(len(experience.stats(self.db)), 4)
        rows = experience.recent(self.db, kind="calibration")
        self.assertEqual(len(rows), 3)
        self.assertEqual(sorted(r["complexity"] for r in rows), ["large", "large", "small"])

    def test_conflict_and_release(self):
        first = self.reserve(["secret-path"], ["input"])
        self.reserve(["other"], ["input"])
        for args in [(["SECRET-path"], []), (["input"], []), ([], ["secret-path"])]:
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                self.reserve(*args)
        experience.update(self.db, first, "reworked", {"corrections": 1})
        self.reserve(["secret-path"])
        self.assertNotIn("secret-path", repr(list(self.db.iterdump())))

    def test_unknown_cloud_job_holds_paths_without_stopping_other_jobs(self):
        ref = self.reserve(["waiting.py"])
        experience.update(self.db, ref, "unknown")
        for i in range(12):
            self.reserve([f"independent-{i}.py"])
        self.assertEqual(len(experience.running(self.db)), 13)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.reserve(inputs=["waiting.py"])
        experience.update(self.db, ref, "infra")
        self.reserve(["waiting.py"])

    def test_legacy_limit_ignored_without_overwriting_private_policy(self):
        path = Path(os.environ["ADAPTIVE_HOME"]) / "preferences.json"
        original = '{"max_parallel":1,"max_local":3}'
        path.write_text(original)
        conf = settings.config()
        self.assertNotIn("max_parallel", conf)
        self.assertEqual(conf["max_local"], 3)
        self.assertEqual(path.read_text(), original)

    def test_local_worker_and_isolated_share_unknown_and_starting_reservations(self):
        self.reserve(agent="opencode2")
        ref = experience.reserve(
            self.db, self.conf, "opencode2", "local", None, "search", "mixed", "bounded", "isolated"
        )
        experience.update(self.db, ref, "unknown")
        with self.assertRaisesRegex(ValueError, "Local capacity"):
            self.reserve(agent="opencode2")
        for _ in range(6):
            self.reserve()
        experience.update(self.db, ref, "infra")
        self.reserve(agent="opencode2")
        self.assertEqual(experience.local_active(experience.running(self.db)), 2)

    def test_new_reservations_are_additional_to_an_earlier_server_sample(self):
        path = settings.home() / "telemetry.json"
        self.conf["telemetry_file"] = str(path)
        path.write_text(json.dumps({"ts": time.time() - 1, "active": 1}))
        self.reserve(agent="opencode2")
        with self.assertRaisesRegex(ValueError, "Local capacity"):
            self.reserve(agent="opencode2")
        # A newer sample can already include our own running job.
        path.write_text(json.dumps({"ts": time.time(), "active": 1}))
        self.reserve(agent="opencode2")
        self.assertEqual(len(experience.running(self.db)), 2)

    def test_external_load_expires_and_nonlocal_opencode_does_not_take_a_slot(self):
        path = settings.home() / "telemetry.json"
        self.conf["telemetry_file"] = str(path)
        path.write_text(json.dumps({"ts": time.time() - 61, "active": 10}))
        self.conf["routes"]["opencode2"]["billing"] = "subscription"
        for _ in range(5):
            self.reserve(agent="opencode2")
        self.conf["routes"]["opencode2"]["billing"] = "local"
        self.reserve(agent="opencode2")
        self.reserve(agent="opencode2")
        self.assertEqual(experience.local_active(experience.running(self.db)), 2)

    def test_local_slots(self):
        self.conf["max_local"] = 1
        self.reserve(agent="opencode2")
        with self.assertRaisesRegex(ValueError, "Local"):
            self.reserve(agent="opencode2")
        self.reserve()

    def test_separate_infra_and_late_defects(self):
        first = self.reserve()
        experience.update(self.db, first, "accepted", {"elapsed_s": 4})
        experience.update(self.db, self.reserve(), "reworked", {"elapsed_s": 8})
        experience.update(self.db, self.reserve(), "infra", {"elapsed_s": 30})
        row = experience.stats(self.db, project=experience.project())[0]
        self.assertEqual((row["n"], row["first_pass_pct"], row["median"]["elapsed_s"]), (2, 50, 6))
        experience.update(self.db, first, "defect")
        self.assertEqual(experience.stats(self.db)[0]["accepted_pct"], 50)
        with self.assertRaisesRegex(ValueError, "already"):
            experience.update(self.db, first, "accepted")

    def test_invalid_metrics(self):
        for value in (-1, float("nan"), float("inf")):
            with self.assertRaisesRegex(ValueError, "metrics"):
                experience.update(self.db, self.reserve(), "accepted", {"review_s": value})
