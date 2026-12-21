"""Regression contracts for adaptive-orchestrator/scripts/recommendation.recommend.

Only synthetic fixtures are used. The documented result fields are:

- "recommended": an agent name ("codex", "kimi", "opencode2", "cursor") or None
- "candidates": list of eligible route dicts, each with an "agent" key
- "excluded": list of blocked/unfit route dicts, each with an "agent" key

No exact ranking or ordering is required beyond the contracts below.
"""

import copy
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "adaptive-orchestrator" / "scripts"))

from recommendation import recommend

AGENTS = {"codex", "kimi", "opencode2", "cursor"}
LOCAL_ONLY_AGENTS = {"opencode2"}
# Configured maximum context any route may serve, in tokens.
CONTEXT_LIMIT = 2_000_000


def make_window(**overrides):
    window = {"left_pct": 80, "usable": 70, "risk": "safe", "fresh": True, "reset_at": 1700007200}
    window.update(overrides)
    return window


def make_limits():
    return {
        "codex": {"status": "ok", "windows": {"weekly": make_window()}},
        "cursor": {"status": "ok", "windows": {"Cursor Models": make_window()}},
        "kimi": {"status": "ok", "windows": {"session": make_window(), "monthly": make_window()}},
    }


def make_snap():
    """Fresh, fully independent synthetic snapshot."""
    return {
        "at": 1700000000,
        "installed": ["codex", "opencode2", "kimi", "cursor"],
        "models": {
            "codex": [{"id": "gpt-6.3-astra", "efforts": ["medium", "high"]}],
            "cursor": [{"id": "composer-2.5", "efforts": []}],
        },
        "kimi_default_ok": True,
        "local": {
            "adapter": True,
            "cli": True,
            "configured": True,
            "queue": 0,
            "active": 0,
            "gpu_pct": 0,
        },
        "missing": [],
        "workload": {"reserved": [], "workspace_live": {}, "active_dispatches": [], "partial": False},
        "limits": make_limits(),
    }


def candidates_agents(result):
    return {route["agent"] for route in result["candidates"]}


def excluded_agents(result):
    return {route["agent"] for route in result["excluded"]}


class RecommendPolicyTest(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        env = patch.dict(os.environ, {"ADAPTIVE_HOME": state.name})
        env.start()
        self.addCleanup(env.stop)
        conf_path = ROOT / "adaptive-orchestrator" / "config" / "preferences.json"
        self.conf = json.loads(conf_path.read_text())

    def conf_with(self, **changes):
        """Independent conf copy with policy overrides applied."""
        conf = copy.deepcopy(self.conf)
        conf.update(changes)
        return conf

    def assertResultShape(self, result):
        self.assertIn("recommended", result)
        self.assertIn("candidates", result)
        self.assertIn("excluded", result)
        self.assertIsInstance(result["candidates"], list)
        self.assertIsInstance(result["excluded"], list)
        recommended = result["recommended"]
        self.assertTrue(recommended is None or recommended in AGENTS)
        for route in result["candidates"] + result["excluded"]:
            self.assertIn("agent", route)
            self.assertIn(route["agent"], AGENTS)


class TestResultShape(RecommendPolicyTest):
    def test_default_call_shape(self):
        result = recommend(self.conf, make_snap())
        self.assertResultShape(result)


class TestRouting(RecommendPolicyTest):
    def test_urgent_queue_goes_to_codex(self):
        result = recommend(self.conf, make_snap(), kind="queue", urgent=True)
        self.assertEqual(result["recommended"], "codex")

    def test_independent_non_urgent_tests_go_to_opencode2(self):
        result = recommend(self.conf, make_snap(), kind="tests", independent=True)
        self.assertEqual(result["recommended"], "opencode2")

    def test_large_context_goes_to_kimi(self):
        result = recommend(
            self.conf, make_snap(), kind="context", input_bytes=849290, context_tokens=780000
        )
        self.assertEqual(result["recommended"], "kimi")


class TestLocalOnly(RecommendPolicyTest):
    def test_local_only_argument_restricts_candidates_to_opencode2(self):
        result = recommend(self.conf, make_snap(), local_only=True)
        self.assertResultShape(result)
        self.assertLessEqual(candidates_agents(result), LOCAL_ONLY_AGENTS)
        self.assertEqual(result["recommended"], "opencode2")

    def test_conf_local_only_restricts_candidates_to_opencode2(self):
        result = recommend(self.conf_with(local_only=True), make_snap())
        self.assertResultShape(result)
        self.assertLessEqual(candidates_agents(result), LOCAL_ONLY_AGENTS)
        self.assertEqual(result["recommended"], "opencode2")

    def test_no_cloud_fallback_when_local_route_excluded(self):
        # The only local route is blocked; a cloud agent must not be offered.
        conf = self.conf_with(worker_blocks={"opencode2": "test-block"})
        result = recommend(conf, make_snap(), local_only=True)
        self.assertIsNone(result["recommended"])
        self.assertNotIn("opencode2", candidates_agents(result))


class TestKimiExclusion(RecommendPolicyTest):
    LARGE_CONTEXT = {"kind": "context", "input_bytes": 849290, "context_tokens": 780000}

    def assert_kimi_excluded_but_request_served(self, snap):
        result = recommend(self.conf, snap, **self.LARGE_CONTEXT)
        self.assertResultShape(result)
        self.assertNotIn("kimi", candidates_agents(result))
        # Another eligible local route still handles the large context.
        self.assertEqual(result["recommended"], "opencode2")

    def test_exhausted_kimi_session_excludes_kimi(self):
        snap = make_snap()
        snap["limits"]["kimi"]["windows"]["session"] = make_window(
            left_pct=0, usable=0, risk="exhausted"
        )
        self.assert_kimi_excluded_but_request_served(snap)

    def test_stale_kimi_status_excludes_kimi(self):
        snap = make_snap()
        snap["limits"]["kimi"]["status"] = "stale"
        for window in snap["limits"]["kimi"]["windows"].values():
            window["fresh"] = False
        self.assert_kimi_excluded_but_request_served(snap)

    def test_kimi_default_ok_false_excludes_kimi(self):
        snap = make_snap()
        snap["kimi_default_ok"] = False
        self.assert_kimi_excluded_but_request_served(snap)


class TestRouteEligibility(RecommendPolicyTest):
    def test_codex_absent_without_model_in_catalog(self):
        snap = make_snap()
        snap["models"].pop("codex")
        result = recommend(self.conf, snap)
        self.assertResultShape(result)
        self.assertNotIn("codex", candidates_agents(result))
        self.assertNotEqual(result["recommended"], "codex")

    def test_blocked_agent_in_worker_blocks_is_rejected(self):
        # Independent work normally goes to opencode2; blocking it must remove
        # it from every offered route.
        conf = self.conf_with(worker_blocks={"opencode2": "test-block"})
        result = recommend(conf, make_snap(), independent=True)
        self.assertResultShape(result)
        self.assertNotEqual(result["recommended"], "opencode2")
        self.assertNotIn("opencode2", candidates_agents(result))
        self.assertIn("opencode2", excluded_agents(result))

    def test_missing_cursor_pool_is_never_offered(self):
        snap = make_snap()
        snap["limits"]["cursor"]["windows"] = {"Other Models": make_window()}
        result = recommend(self.conf, snap)
        self.assertResultShape(result)
        self.assertNotIn("cursor", candidates_agents(result))
        self.assertNotEqual(result["recommended"], "cursor")

    def test_request_beyond_configured_context_gets_no_route(self):
        snap = make_snap()
        result = recommend(self.conf, snap, kind="context", context_tokens=CONTEXT_LIMIT + 500_000)
        self.assertResultShape(result)
        self.assertIsNone(result["recommended"])
        self.assertEqual(result["candidates"], [])


class TestCapacityAndPurity(RecommendPolicyTest):
    def test_busy_local_capacity_removes_local_route(self):
        snap = make_snap()
        # Local capacity (max_local) is saturated.
        snap["local"]["active"] = 2
        snap["local"]["queue"] = 1
        result = recommend(self.conf, snap, independent=True)
        self.assertResultShape(result)
        self.assertNotIn("opencode2", candidates_agents(result))
        self.assertNotEqual(result["recommended"], "opencode2")

    def test_cloud_load_is_not_a_global_admission_limit(self):
        snap = make_snap()
        snap["workload"]["reserved"] = [
            {"agent": agent, "status": "active"}
            for agent in ("codex", "cursor", "kimi")
            for _ in range(8)
        ]
        result = recommend(self.conf, snap, independent=True, external_check=True)
        self.assertResultShape(result)
        self.assertEqual(candidates_agents(result), AGENTS)
        self.assertIsNone(result["slots_left"])
        self.assertEqual(result["local_slots_left"], 2)
        snap["workload"]["reserved"].extend([{"agent": "opencode2"}] * 2)
        limited = recommend(self.conf, snap, independent=True, external_check=True)
        self.assertEqual(candidates_agents(limited), AGENTS - {"opencode2"})
        self.assertEqual(limited["local_slots_left"], 0)

    def test_recommend_does_not_mutate_nested_conf_or_snap(self):
        conf = copy.deepcopy(self.conf)
        snap = make_snap()
        conf_before = copy.deepcopy(conf)
        snap_before = copy.deepcopy(snap)
        recommend(conf, snap, urgent=True)
        recommend(conf, snap, local_only=True, independent=True)
        recommend(conf, snap, kind="context", input_bytes=849290, context_tokens=780000)
        self.assertEqual(conf, conf_before)
        self.assertEqual(snap, snap_before)


if __name__ == "__main__":
    unittest.main()
