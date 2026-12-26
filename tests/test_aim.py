"""Offline AI Model Platform fixtures. No server, credentials, SSH, or model calls."""

import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_team_flow import TeamFixture, block, workload
import aim
import aim_probe as probe
import experience
import settings
import team_plan
import verification


class Probe(unittest.TestCase):
    def setUp(self):
        self.d = dict(
            service_name="test",
            namespace="models",
            node_port=31000,
            endpoint_url="http://test.models.svc.cluster.local:8000",
            status="running",
            gpu_ids=[0, 1],
            litellm_aliases=list(probe.ALIASES),
        )
        self.routes = [
            dict(
                model_name=name,
                litellm_params=dict(
                    api_base=self.d["endpoint_url"] + "/v1",
                    model="hosted_vllm/" + probe.BASE,
                    chat_template_kwargs={"enable_thinking": flag},
                ),
            )
            for name, flag in probe.ALIASES.items()
        ]
        self.metrics = "\n".join(
            "vllm:" + key + '{engine="0",model_name="' + probe.BASE + '"} ' + str(n)
            for key, n in (
                ("num_requests_running", 1),
                ("num_requests_waiting", 0),
                ("kv_cache_usage_perc", 0.2),
            )
        )
        self.data = {
            "/api/deployments": [self.d],
            "/api/litellm/models": self.routes,
            "/v1/models": dict(data=[dict(id=probe.BASE, max_model_len=1048576)]),
            "/api/gpus/status": dict(
                available=True,
                gpus=[dict(index=i, utilization_pct=n) for i, n in enumerate([40, 70, 99])],
            ),
            "/metrics": self.metrics,
        }
        stub = patch("aim_probe.get", side_effect=lambda path, *args: self.data[path])
        stub.start()
        self.addCleanup(stub.stop)

    def test_verify_both_routes_and_only_attached_gpus(self):
        with patch("aim_probe.instance", return_value=("a" * 24, 1)):
            sample = probe.probe()
            self.assertEqual((sample["gpu_pct"], sample["kv"], sample["active"]), (70, 0.2, 1))
            self.routes[1]["litellm_params"]["chat_template_kwargs"]["enable_thinking"] = True
            with self.assertRaises(ValueError):
                probe.probe()

    def test_reject_duplicate_routes_and_unrelated_engine(self):
        self.routes.append(self.routes[0])
        with self.assertRaises(ValueError):
            probe.deployment()
        self.routes.pop()
        self.routes[1]["litellm_params"]["api_base"] = "http://wrong/v1"
        with self.assertRaises(ValueError):
            probe.deployment()

    def test_restart_during_sampling_and_missing_gpu(self):
        with patch("aim_probe.instance", side_effect=[("a", 1), ("b", 2), ("b", 2)]):
            with self.assertRaises(ValueError):
                probe.probe()
            self.data["/api/gpus/status"]["gpus"].pop(0)
            with self.assertRaises(ValueError):
                probe.probe()

    def test_wrong_endpoint_or_not_ready(self):
        ep = dict(
            conditions=dict(ready=True),
            targetRef=dict(name="pod", namespace="models", kind="Pod", uid="a"),
        )
        svc = dict(spec=dict(ports=[dict(nodePort=31000, port=8000)]))
        slices = dict(items=[dict(endpoints=[ep])])
        pod = dict(
            metadata=dict(uid="a"),
            status=dict(
                containerStatuses=[
                    dict(
                        containerID="cr:42",
                        ready=True,
                        state=dict(running=dict(startedAt="2026-12-24T00:00:00Z")),
                    )
                ]
            ),
        )
        with patch("aim_probe.kube", side_effect=[svc, slices, pod, svc, svc, slices, svc, slices]):
            self.assertEqual(len(probe.instance("models", "test", 31000)[0]), 24)
            with self.assertRaises(ValueError):
                probe.instance("models", "test", 31001)
            ep["conditions"]["ready"] = False
            with self.assertRaises(ValueError):
                probe.instance("models", "test", 31000)
            slices["items"].append(slices["items"][0])
            with self.assertRaises(ValueError):
                probe.instance("models", "test", 31000)

    def test_metrics_must_be_complete_unique_and_finite(self):
        for m in (
            "",
            self.metrics + "\n" + self.metrics,
            self.metrics.replace("0.2", "NaN"),
            self.metrics.replace(probe.BASE, "other"),
            self.metrics.replace("} 1", "} 1.5"),
        ):
            with self.assertRaises(ValueError):
                probe.counters(m)


class Connection(TeamFixture):
    def setUp(self):
        super().setUp()
        self.profile = Path(self.tmp_folder()) / "platform.json"
        self.profile.write_text(json.dumps({"ssh": "lab"}))
        self.conf = settings.config()
        self.data = dict(
            engine="a" * 24,
            engine_started=time.time() - 10000,
            ts=time.time(),
            gpu_pct=0,
            active=0,
            queue=0,
            context=1048576,
            parallel=None,
            kv=0,
        )
        stub = patch("aim.fetch", return_value=self.data)
        self.probe = stub.start()
        self.addCleanup(stub.stop)
        self.snap["local"].update(aim.parse(self.data, time.time()))

    def reserve_local(self, model):
        return experience.reserve(
            self.db, self.conf, "opencode2", model, None, "search", "python", "bounded", "isolated"
        )

    def test_ssh_opt_in_only_with_safe_alias_and_one_source(self):
        for v in ("-V", "abc; exit", "name with space", None):
            self.profile.write_text(json.dumps({"ssh": v}))
            with self.assertRaises(ValueError):
                settings.config()
        self.profile.unlink()
        self.assertNotIn("platform_ssh", settings.config())
        self.profile.write_text('{"ssh":"lab"}')
        self.profile.with_name("preferences.json").write_text('{"telemetry_file":"/local"}')
        with self.assertRaises(ValueError):
            settings.config()

    def test_private_cache_and_ssh_outage(self):
        for _ in range(2):
            self.assertEqual(aim.sample(self.conf, time.time())["active"], 0)
        self.probe.assert_called_once_with("lab")
        self.probe.side_effect = TimeoutError("do not expose private information")
        with self.assertRaises(ValueError):
            self.reserve_local(aim.THINK)
        self.assertFalse(experience.running(self.db))
        # Failed live refresh invalidates the positive cache.
        self.assertEqual(aim.sample(self.conf, time.time())["metrics"], "platform_unavailable")
        self.assertNotIn("private", str(self.call("assist", "find", "-f", "sample", "--dry-run")))
        self.assertEqual(self.call("assist", "find", "-f", "sample")["mode"], "direct")

    def test_reject_stale_or_corrupt(self):
        for change in [
            dict(ts=time.time() - 30),
            dict(ts=time.time() + 60),
            dict(kv=1.1),
            dict(gpu_pct=False),
            dict(context=128000),
            dict(active=None),
            dict(queue=-1),
            dict(engine=""),
            dict(parallel=0),
        ]:
            self.probe.return_value = dict(self.data, **change)
            self.assertEqual(aim.capacity(self.conf, aim.sample(self.conf, time.time(), True)), 0)

    def test_pressure_blocks_recommendation_and_booking(self):
        for changes, limit in [
            ({}, 2),
            ({"queue": 1}, 0),
            ({"kv": 0.9}, 0),
            ({"kv": 0.7}, 1),
            ({"gpu_pct": 90}, 1),
            ({"parallel": 1}, 1),
            ({"parallel": 6}, 2),
        ]:
            self.probe.return_value = dict(self.data, **changes)
            sample = aim.sample(self.conf, time.time(), True)
            self.assertEqual(team_plan.capacity(self.conf, dict(local=sample), 0)["local"], limit)
            if not limit:
                with self.assertRaises(ValueError):
                    self.reserve_local(aim.THINK)

    def test_one_pool_and_model_history(self):
        self.reserve_local(aim.THINK)
        self.reserve_local(aim.QUICK)
        with self.assertRaises(ValueError):
            self.reserve_local(aim.QUICK)
        self.assertEqual({r["model"] for r in experience.running(self.db)}, {aim.THINK, aim.QUICK})
        self.assertEqual(self.db.execute("select count(*) from engines").fetchone()[0], 2)
        self.assertEqual(self.probe.call_count, 3)

    def test_restart_required_for_lost_untracked_client(self):
        job = self.reserve_local(aim.THINK)
        with self.db:
            self.db.execute("DELETE FROM local_clients")
            self.db.execute("UPDATE jobs SET updated=updated-7200,started=started-7200")
        flags = ("slots", "--release", job, "--confirmed-inactive", "--confirmed-owner-gone")
        with (
            patch.dict("os.environ", {"ORCA_AGENT_SESSION_ID": "next"}),
            patch("discovery.fetch", return_value={"agents": []}),
        ):
            with self.assertRaisesRegex(ValueError, "untracked_without_restart"):
                self.call(*flags)
            self.data.update(engine_started=time.time() - 90, engine="b" * 24, active=1)
            with self.assertRaisesRegex(ValueError, "need_fresh_idle_server"):
                self.call(*flags)
            self.data.update(active=0)
            self.assertTrue(self.call("slots")["reservations"][0]["engine_restarted"])
            self.assertEqual(self.call(*flags)["status"], "infra")

    def test_auto_explicit_and_no_platform(self):
        self.assertEqual(verification.select_qwen(self.conf, "auto", "search"), aim.QUICK)
        self.assertEqual(verification.select_qwen(self.conf, "auto", "review"), aim.THINK)
        self.conf.pop("platform_ssh")
        with self.assertRaises(ValueError):
            verification.select_qwen(self.conf, "no-think", "search")
        self.assertEqual(verification.select_qwen(self.conf, "auto", "search"), aim.THINK)

    def test_assist_auto_defaults_to_think_even_for_search(self):
        with patch("assist.prepare", return_value=(None, [], "")):
            for option, expected in [("auto", aim.THINK), ("no-think", aim.QUICK)]:
                result = self.call(
                    "assist",
                    "test",
                    "-f",
                    "sample",
                    "--kind",
                    "search",
                    "--qwen",
                    option,
                    "--dry-run",
                )
                self.assertEqual(result["model"], expected)

    def test_team_alias_survives_planning_and_launch(self):
        with self.assertRaisesRegex(ValueError, "isolated"):
            team_plan.normalize(workload(block(qwen="no-think")))
        spec = workload(block(via="ask", role="research", qwen="no-think"))
        with (
            patch("verification.inspect_local", return_value={"model": aim.QUICK}),
            patch("orchestrator.inspect_local"),
            patch("orchestrator.isolated", return_value=("answer", aim.QUICK, {})) as generate,
        ):
            team = self.start(spec)
            result = self.team("launch", team, doc=spec)
            self.assertFalse(result["partial"])
            self.assertEqual(generate.call_args.kwargs["model"], aim.QUICK)
