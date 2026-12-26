"""Black-box contract for the optional root manifest flag `critical`.

Only coordinator blocks execute. Never starts a real worker or reads live data.
"""

import json
import sys
from pathlib import Path
from unittest.mock import patch

from tests.test_team_flow import TeamFixture, block, workload

OK = [sys.executable, "-B", "-c", "pass"]
FAIL = [sys.executable, "-B", "-c", "raise SystemExit(7)"]


class Critical(TeamFixture):
    """Coordinator-only blocks. Each test targets one rule of the critical contract."""

    def setUp(self):
        super().setUp()
        check = patch("team_plan.child_available", return_value=True)
        check.start()
        self.addCleanup(check.stop)

    def approved(self, **opts):
        source = workload(block(via="coordinator"), **opts)
        team = self.start(source)
        receipt = self.team("launch", team, doc=source)["results"]["logic"]
        self.team("done", team, receipt["job"], "--outcome", "accepted")
        return team

    def final_command(self):
        marker = Path(self.tmp_folder()) / "final-ran"
        return [sys.executable, "-B", "-c", f"open({str(marker)!r},'w').close()"]

    def ran(self):
        return (Path(self.tmp_folder()) / "final-ran").exists()

    def test_critical_true_sets_effective_guard_count(self):
        for requested, effective in ((None, 1), (0, 1), (2, 2), (3, 3)):
            opts = {"critical": True}
            if requested is not None:
                opts["guard_count"] = requested
            doc = workload(block(via="coordinator"), **opts)
            with self.subTest(requested=requested):
                started = self.team("start", doc=doc)
                self.assertEqual(started["guard_count"], effective)
                self.assertEqual(self.team("next", started["team"])["guard_count"], effective)

    def test_critical_must_be_boolean_and_may_be_omitted(self):
        base = workload(block(via="coordinator"))
        for value in ("true", 1, 0, []):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.team("plan", doc=dict(base, critical=value))
        self.assertIn("plans", self.team("plan", doc=base))

    def test_critical_false_or_absent_preserves_ordinary_behavior(self):
        for opts in ({"critical": False}, {}):
            with self.subTest(opts=opts):
                team = self.approved(**opts)
                self.assertEqual(self.team("next", team)["guard_count"], 0)
                result = self.team("finish", team, check=OK)
                self.assertTrue(result["first_pass"])

    def test_critical_finish_requires_guard_before_running_commands(self):
        team = self.approved(critical=True)
        with self.assertRaises(ValueError):
            self.team("finish", team, check=self.final_command())
        self.assertFalse(self.ran())
        self.assertTrue(self.team("next", team)["finish_ready"])

    def test_critical_separate_guard_and_final_command_work(self):
        team = self.approved(critical=True)
        result = self.team("finish", team, "--guard", json.dumps(OK), check=self.final_command())
        self.assertTrue(result["first_pass"])
        self.assertTrue(self.ran())

    def test_critical_finish_rejects_final_command_used_as_guard(self):
        team = self.approved(critical=True)
        command = self.final_command()
        with self.assertRaises(ValueError):
            self.team("finish", team, "--guard", json.dumps(command), check=command)
        self.assertFalse(self.ran())
        self.assertTrue(self.team("next", team)["finish_ready"])

    def test_critical_failed_guard_leaves_the_team_open(self):
        team = self.approved(critical=True)
        command = self.final_command()
        with self.assertRaises(ValueError):
            self.team("finish", team, "--guard", json.dumps(FAIL), check=command)
        self.assertFalse(self.ran())
        self.assertTrue(self.team("next", team)["finish_ready"])
        result = self.team("finish", team, "--guard", json.dumps(OK), check=command)
        self.assertTrue(self.ran())
        self.assertFalse(result["first_pass"])

    def test_replan_cannot_drop_critical_or_lower_guards(self):
        doc = workload(
            block("alpha", via="coordinator"),
            block("beta", via="coordinator"),
            critical=True,
            guard_count=2,
        )
        team = self.start(doc)
        without_flag = dict(doc)
        without_flag.pop("critical")
        no_count = {k: v for k, v in doc.items() if k != "guard_count"}
        edits = (
            without_flag,  # Dropping the flag fails even with the guard count retained.
            dict(without_flag, guard_count=1),
            dict(doc, guard_count=1),
            no_count,  # Effective guards drop from two to one.
        )
        for index, edit in enumerate(edits):
            with self.subTest(edit=index), self.assertRaises(ValueError):
                self.team("replan", team, doc=edit)
        after = self.team("replan", team, doc=dict(doc, guard_count=3))
        self.assertEqual(after["scope"], "pending_only")

    def test_single_file_rejects_differing_critical_flags(self):
        split = workload(
            block("logic", 80, targets=["new/logic.py"]),
            block("suite", 45, role="tests", targets=["new/test.py"]),
        )
        single = workload(
            block(
                "author",
                85,
                via="child",
                agent="codex",
                targets=["new/logic.py", "new/test.py"],
            ),
        )
        path = self.manifest.with_name("one-private.json")
        for left, right in (
            (dict(split, critical=True), single),
            (split, dict(single, critical=True)),
            # Equal effective guard counts do not excuse differing critical flags.
            (dict(split, critical=True, guard_count=1), dict(single, guard_count=1)),
        ):
            path.write_text(json.dumps(right))
            with self.subTest(split=left.get("critical"), single=right.get("critical")):
                with self.assertRaises(ValueError):
                    self.team("plan", "--single-file", str(path), doc=left)
        path.write_text(json.dumps(dict(single, critical=True)))
        data = self.team("plan", "--single-file", str(path), doc=dict(split, critical=True))
        self.assertFalse(data["comparison"]["launched"])
        self.assertIn("decision", data["comparison"])
