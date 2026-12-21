import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator" / "scripts"))

from field_signals import signal


class DevelopmentSignalsTest(unittest.TestCase):
    def test_development_rows_preserve_times_and_optional_details(self):
        row = {
            "accepted": 0,
            "passed": 7,
            "total": 9,
            "s": 1.23456,
            "check_s": 0.98765,
            "missed": ["alpha", "beta"],
            "extra": {"cold": True, "strict": False, "numbers": 3, "private": 9},
            "private": "omit",
        }
        profile = {"development": {"queue": row}}
        original = copy.deepcopy(profile)

        self.assertEqual(
            signal(profile, "queue"),
            {
                "source": "queue",
                "n": 1,
                "accepted": False,
                "passed": 7,
                "total": 9,
                "s": 1.23456,
                "check_s": 0.98765,
                "missed": ["alpha", "beta"],
                "extra": {"cold": True, "strict": False, "numbers": 3},
            },
        )
        self.assertEqual(profile, original)

    def test_full_score_does_not_imply_acceptance(self):
        profile = {
            "development": {
                "quota": {
                    "accepted": False,
                    "passed": 4,
                    "total": 4,
                    "s": 2.0,
                    "check_s": 0.25,
                }
            }
        }
        self.assertFalse(signal(profile, "quota")["accepted"])

    def test_each_development_family_uses_its_own_row(self):
        for family in ("queue", "quota", "browser", "inbox", "corpus"):
            with self.subTest(family=family):
                profile = {
                    "development": {
                        family: {
                            "accepted": True,
                            "passed": 1,
                            "total": 1,
                            "s": 3,
                            "check_s": 1,
                        }
                    }
                }
                self.assertEqual(signal(profile, family)["source"], family)

    def test_mutation_signal_has_no_other_test_quality_fields(self):
        profile = {
            "test_quality": {
                "tests": 80,
                "detected": 19,
                "total": 24,
                "groups": ["parser"],
                "keyboard": True,
                "contrast": False,
            }
        }
        self.assertEqual(
            signal(profile, "tests"),
            {"source": "mutations", "n": 1, "passed": 19, "total": 24},
        )


class MeasurementSignalsTest(unittest.TestCase):
    def setUp(self):
        self.rows = {
            "small": {"bytes": 5296, "s": 1.11119, "passed": 2, "total": 3},
            "medium": {
                "bytes": 82046,
                "s": 4.0,
                "passed": 5,
                "total": 6,
                "first_input": 700,
            },
            "near_a": {
                "bytes": 195456,
                "s": 7.11115,
                "passed": 8,
                "total": 10,
                "first_input": 900,
            },
            "near_b": {
                "bytes": 195485,
                "s": 9.0,
                "passed": 9,
                "total": 11,
                "first_input": 1200,
            },
            "excluded": {
                "bytes": 195460,
                "s": 100.0,
                "passed": 100,
                "total": 100,
                "excluded": True,
            },
            "infra": {
                "bytes": 195470,
                "s": 200.0,
                "passed": 200,
                "total": 200,
                "infra": True,
            },
            "large": {"bytes": 849290, "s": 15.0, "passed": 1, "total": 2},
            "large_repeat": {
                "bytes": 849376,
                "s": 17.0,
                "passed": 2,
                "total": 3,
                "first_input": 5000,
            },
        }

    def test_context_selects_closest_size_and_nearby_observations(self):
        self.assertEqual(
            signal({"context": self.rows}, "context", 195500),
            {
                "source": "context",
                "n": 2,
                "passed": 17,
                "total": 21,
                "s": 8.056,
                "bytes": 195485,
                "first_input": 1200,
                "beyond": False,
            },
        )

    def test_code_aggregates_all_valid_entries(self):
        self.assertEqual(
            signal({"code": self.rows}, "code", 195500),
            {
                "source": "code",
                "n": 6,
                "passed": 27,
                "total": 35,
                "s": 8.056,
                "bytes": 849376,
                "first_input": 5000,
                "beyond": False,
            },
        )

    def test_missing_context_input_uses_largest_size_and_median(self):
        observed = signal({"context": self.rows}, "context")
        self.assertEqual(observed["n"], 2)
        self.assertEqual(observed["s"], 16.0)
        self.assertEqual(observed["bytes"], 849376)
        self.assertEqual(observed["first_input"], 5000)
        self.assertNotIn("beyond", observed)

    def test_zero_input_also_uses_largest_size(self):
        observed = signal({"context": self.rows}, "context", 0)
        self.assertEqual(observed["bytes"], 849376)
        self.assertNotIn("beyond", observed)

    def test_closest_tie_selects_smaller_size(self):
        rows = {
            "low": {"bytes": 1000, "s": 2.0, "passed": 1, "total": 2},
            "high": {"bytes": 1200, "s": 4.0, "passed": 3, "total": 4},
        }
        observed = signal({"context": rows}, "context", 1100)
        self.assertEqual(observed["bytes"], 1000)
        self.assertEqual(observed["s"], 2.0)

    def test_one_percent_window_is_inclusive(self):
        rows = {
            "center": {"bytes": 10000, "s": 1.0, "passed": 1, "total": 2},
            "edge": {"bytes": 10100, "s": 3.0, "passed": 2, "total": 3},
            "outside": {"bytes": 10101, "s": 8.0, "passed": 8, "total": 9},
        }
        observed = signal({"context": rows}, "context", 10000)
        self.assertEqual(observed["n"], 2)
        self.assertEqual(observed["passed"], 3)
        self.assertEqual(observed["s"], 2.0)

    def test_beyond_uses_all_valid_rows_not_only_selected_rows(self):
        rows = {
            "small": {"bytes": 1000, "s": 1.0, "passed": 1, "total": 1},
            "large": {"bytes": 2000, "s": 2.0, "passed": 1, "total": 1},
        }
        self.assertFalse(signal({"code": rows}, "code", 2020)["beyond"])
        self.assertTrue(signal({"code": rows}, "code", 2021)["beyond"])

    def test_missing_first_input_is_not_zero(self):
        rows = {
            "unknown": {"bytes": 1000, "s": 1.0, "passed": 1, "total": 1},
            "known": {
                "bytes": 1001,
                "s": 2.0,
                "passed": 1,
                "total": 1,
                "first_input": 800,
            },
        }
        self.assertEqual(signal({"code": rows}, "code")["first_input"], 800)

    def test_measurements_do_not_mutate_profile(self):
        profile = {"context": self.rows}
        original = copy.deepcopy(profile)
        signal(profile, "context", 195500)
        self.assertEqual(profile, original)


class MissingSignalsTest(unittest.TestCase):
    def test_missing_or_unknown_families_return_empty_observation(self):
        for profile, family in (
            ({}, "queue"),
            ({"development": {}}, "inbox"),
            ({}, "tests"),
            ({}, "code"),
            ({"context": {}}, "context"),
            ({"context": {"old": {"bytes": 1, "excluded": True}}}, "context"),
            ({"code": {"setup": {"bytes": 1, "infra": True}}}, "code"),
            ({}, "unknown"),
        ):
            with self.subTest(profile=profile, family=family):
                self.assertEqual(signal(profile, family), {})


if __name__ == "__main__":
    unittest.main()
