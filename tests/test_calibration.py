from copy import deepcopy
from datetime import date
from unittest import TestCase
from unittest.mock import patch
import json

from tests.test_analytics import State
import calibration
import experience
from tools import export_calibration


class Suite(TestCase):
    def setUp(self):
        self.data = {k: c["expected"] for k, c in calibration.suite().items()}

    def test_schema(self):
        self.assertEqual(len(self.data), 8)
        self.assertEqual(len(calibration.grade(self.data)), 8)
        self.assertTrue(
            all(c["prompt"] and c["language"] and c["kind"] for c in calibration.suite().values())
        )

    def test_wrong_type(self):
        data = deepcopy(self.data)
        data["two-lock-deadlock-review"]["deadlockPossible"] = 1
        self.assertEqual(len(calibration.grade(data)), 7)

    def test_only_one_result(self):
        text = json.dumps(self.data)
        self.assertEqual(calibration.report_body("Answer " + text + "."), self.data)
        with self.assertRaises(ValueError):
            calibration.report_body(text + " or " + text)

    def test_blind(self):
        self.assertNotIn("worker_done", calibration.question())
        self.assertNotIn('"secondCallAppends":', calibration.question())


class Score(State):
    def test_kimi_needs_session_proof_before_scoring(self):
        job = experience.reserve(
            self.db,
            self.conf,
            "kimi",
            "test",
            None,
            "calibration",
            "mixed",
            "bounded",
            "benchmark",
            cohort="test",
            strategy="adaptive",
            sample=calibration.digest(calibration.suite()),
        )
        experience.update(self.db, job, "active", dispatch="ctx_k")
        proof = dict(settled=True, state="succeeded", proof="requested")
        with patch("calibration.evidence", return_value=proof):
            with self.assertRaisesRegex(ValueError, "Unverified Kimi"):
                calibration.collect(self.db, job, {})
        self.assertEqual(experience.lookup(self.db, job)["status"], "active")

    def test_public_export_excludes_ids_and_refuses_unfinished_attempts(self):
        job = experience.reserve(
            self.db,
            self.conf,
            "kimi",
            self.conf["routes"]["kimi"]["configured"],
            None,
            "calibration",
            "mixed",
            "bounded",
            "benchmark",
            cohort="private-label",
            strategy="adaptive",
            sample=calibration.digest(calibration.suite()),
        )

        def export():
            return export_calibration.snapshot(self.db, ["private-label"], date(2026, 12, 21))

        with self.assertRaises(ValueError):
            export()
        actual = {k: c["expected"] for k, c in calibration.suite().items()}
        row = experience.lookup(self.db, job)
        calibration.finish(self.db, row, actual, "verified", {"elapsed_s": 9.25}, row["model"])
        data = export()
        result = data["results"]["kimi/" + row["model"]][0]
        self.assertEqual(result["runs_s"], [9.25])
        self.assertEqual(result["correct"], 8)
        for private in (job, "private-label", "dispatch", "account", next(iter(actual))):
            self.assertNotIn(private, json.dumps(data))

    def test_saved_orca_envelope(self):
        job = experience.reserve(
            self.db,
            self.conf,
            "codex",
            "test",
            "low",
            "calibration",
            "mixed",
            "bounded",
            "benchmark",
            cohort="test",
            strategy="frontier",
            sample=calibration.digest(calibration.suite()),
        )
        experience.update(self.db, job, "active", dispatch="ctx_subject")
        raw = json.dumps({i: c["expected"] for i, c in calibration.suite().items()})
        result = json.dumps({"provenance": "worker_report", "body": "Answers " + raw + "."})
        proof = {
            "settled": True,
            "state": "succeeded",
            "run": "run",
            "task": "task",
            "metrics": {},
            "proof": "launch",
        }
        with (
            patch("calibration.evidence", return_value=proof),
            patch("calibration.orca", return_value={"tasks": [{"id": "task", "result": result}]}),
        ):
            self.assertEqual(calibration.collect(self.db, job)["passed"], 8)
            with self.assertRaises(ValueError):
                calibration.collect(self.db, job)
        self.assertEqual(calibration.report(self.db, "test")[0]["correct"], 8)
