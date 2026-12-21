"""Offline audit of the published evidence and the handbook. No agents, account access or Docker."""

import copy
import json
from pathlib import Path
from statistics import median
import sys
from unittest import TestCase
from unittest.mock import patch
from tools import sync_site

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "study"))
import context
import impact
import publish
import settings


class FieldStudy(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = publish.read()
        cls.jobs = cls.data["attempts"]
        cls.public = publish.build(cls.data)
        cls.profiles = cls.public["profiles"]

    def test_model_evidence_matches_live_skill_and_static_site(self):
        self.assertEqual(self.public, settings.field_study())
        site = sync_site.data()
        self.assertEqual(site["study"]["comparisons"], self.public["comparisons"])
        self.assertEqual(site["study"]["meta"], self.public["meta"])
        with patch.object(settings, "home", return_value=ROOT / "tests/missing"):
            status = settings.baselines(["codex", "opencode2", "cursor", "kimi"])
            for key, v in self.profiles.items():
                prior = settings.card(*key.split("/", 1))
                self.assertEqual(prior["field"], site["cards"][key]["field"])
                self.assertEqual(dict(v, date=self.data["date"]), prior["field"])
                short = status[key]
                self.assertEqual(short["correct"], 16)
                self.assertEqual(short["total"], 16)
                self.assertEqual(short["field"]["proof"], v["proof"])
                self.assertEqual(
                    short["field"]["inbox_mutations"]["detected"], v["test_quality"]["detected"]
                )
            self.assertNotIn("largest_prompt", status["cursor/composer-2.5"]["field"])
            self.assertEqual(
                status[publish.ROUTES["local"]]["field"]["largest_prompt"]["first_input"], 777499
            )

    def test_provenance_and_privacy(self):
        self.assertEqual(self.public["meta"]["attempts"], 63)
        self.assertEqual(self.public["meta"]["proof"], {"verified": 48, "launch": 14, "unconfirmed": 1})
        self.assertEqual(len(self.data["frozen"]), 27)
        self.assertEqual(len([x for x in self.jobs.values() if "answer" in x]), 29)
        for obj in [self.public, self.data]:
            text = json.dumps(obj, allow_nan=False)
            for token in (
                "/Users/",
                "/tmp/",
                "ctx_",
                "sessionId",
                "dispatchId",
                "agentId",
                "accountId",
                "taskId",
            ):
                self.assertNotIn(token, text)
        for k in (
            "began",
            "snapshots",
            "answer",
            "files",
            "brief_sha256",
            "seed",
            "remaining",
            "account",
        ):
            self.assertNotIn('"' + k + '":', json.dumps(self.public))

    def test_proof_and_verdict_guards(self):
        for name, key, value in [
            ("queue-kimi", "verdict", "accepted"),
            ("code-composer", "proof", "verified"),
            ("long-astra", "brief_sha256", "invalid"),
            ("small-local", "rows", 8),
            ("xlask", "rows", 0),
            ("inverse-kimi", "groups_complete", 12),
        ]:
            with self.subTest(name=name):
                data = copy.deepcopy(self.data)
                data["attempts"][name][key] = value
                with self.assertRaises(ValueError):
                    publish.validate(data)
        data = copy.deepcopy(self.data)
        data["attempts"]["queue-astra"]["files"]["cli.py"] = "changed"
        with self.assertRaises(ValueError):
            publish.validate(data)

    def test_repeats_corrections_and_missing_data_do_not_replace_observations(self):
        local = self.profiles[publish.ROUTES["local"]]
        self.assertEqual(local["context"]["small"]["passed"], 3)
        self.assertEqual(local["context"]["small"]["correction"]["rows"], 8)
        self.assertEqual(local["stream"]["n"], 5)
        self.assertEqual(local["stream"]["median_tps"], 341.4)
        self.assertTrue(local["isolated"]["wide"]["infra"])
        self.assertNotIn("passed", local["isolated"]["wide"])
        cursor = self.profiles[publish.ROUTES["composer"]]
        for section, original, repeat, n in [
            ("code", "inverse", "recode", 11),
            ("context", "cross", "recross", 6),
        ]:
            self.assertTrue(cursor[section][original]["excluded"])
            self.assertNotIn("excluded", cursor[section][repeat])
            self.assertEqual(cursor[section][repeat]["passed"], n)
            self.assertEqual(
                self.jobs[original + "-composer"]["brief_sha256"],
                self.jobs[repeat + "-composer"]["brief_sha256"],
            )
        self.assertEqual(cursor["code"]["code"]["delivery"], "transcript")

    def test_team_wall_clock_and_credits(self):
        pair = self.public["comparisons"]["pair"]
        self.assertEqual(pair["accepted"], 3)
        self.assertEqual(len(pair["wall_s"]), 3)
        self.assertEqual(median(pair["wall_s"]), 97.655)
        self.assertEqual(self.public["comparisons"]["solo"]["median_s"], 97.46)
        for row in self.data["pairs"].values():
            self.assertLess(row["wall_s"], row["worker_sum_s"])
        self.assertEqual(pair["codex"], {"output": 5581, "uncached_input": 18939})
        self.assertEqual(self.public["comparisons"]["navigation"]["extra_passed"], 1)
        self.assertEqual(
            sum("files" in v and v["verdict"] == "accepted" for v in self.jobs.values()), 23
        )

    def test_negative_controls_are_not_counted_as_model_calls(self):
        self.assertEqual(
            self.public["comparisons"]["mutations"], {"solo": [24, 24, 24], "pair": [23, 24, 23]}
        )
        self.assertEqual(len(self.profiles), 4)
        for name, total in {"astra": 24, "local": 23, "kimi": 22, "composer": 11}.items():
            row = self.profiles[publish.ROUTES[name]]
            quality = row["test_quality"]
            self.assertEqual(quality["detected"], total)
            self.assertEqual(sum(quality["groups"].values()), total)
            self.assertEqual(quality["keyboard"], name in ("astra", "kimi"))
            self.assertTrue(row["development"]["inbox"]["accepted"])

    def test_score_preserves_types_and_marks_extra_or_missing_keys(self):
        truth = context.create(24)[2]
        wrong = copy.deepcopy(truth)
        zero = next(k for k, v in wrong.items() if v[-1] == 0)
        wrong[zero][-1] = False
        wrong["EXTRA"] = []
        grade = context.score(wrong, truth)
        self.assertEqual((grade["rows"], grade["fields"], grade["extra"]), (7, 31, 1))
        answer = copy.deepcopy(impact.KEY)
        answer["clock"][2] = 1
        del answer["guide"]
        self.assertEqual(impact.score(answer)["groups_complete"], 10)
        self.assertEqual(len(impact.snapshot()), 25)
