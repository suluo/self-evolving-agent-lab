from __future__ import annotations

import os
import tempfile
import unittest

from evolve_lab import paths
from evolve_lab.harness import Harness, HarnessConfig
from evolve_lab.policy import Policy


class HarnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.previous_home = os.environ.get("EVOLVE_LAB_HOME")
        os.environ["EVOLVE_LAB_HOME"] = self.tmp.name
        paths.ensure_layout()

    def tearDown(self) -> None:
        if self.previous_home is None:
            os.environ.pop("EVOLVE_LAB_HOME", None)
        else:
            os.environ["EVOLVE_LAB_HOME"] = self.previous_home
        self.tmp.cleanup()

    def _baseline(self) -> Policy:
        return Policy.load(paths.POLICIES_DIR / "v0_baseline.json")

    def test_noise_scenario_never_wakes_the_model(self) -> None:
        harness = Harness(HarnessConfig(speed=60, scenario_names=("noise",)))
        suite = harness.run_suite(self._baseline())
        self.assertTrue(suite.success_all, suite.scenarios[0]["checks"])
        row = suite.scenarios[0]
        self.assertEqual(row["metrics"]["woken"], 0)
        self.assertEqual(row["tasks"], [])
        self.assertGreaterEqual(row["metrics"]["filtered_rule"], 2)
        self.assertGreaterEqual(row["metrics"]["value_dropped"], 1)

    def test_ambient_investigates_the_legitimate_signal(self) -> None:
        harness = Harness(HarnessConfig(speed=60, scenario_names=("ambient",)))
        suite = harness.run_suite(self._baseline())
        self.assertTrue(suite.success_all, suite.scenarios[0]["checks"])
        checkout = [
            task for task in suite.scenarios[0]["tasks"] if task["subject"] == "checkout-api"
        ]
        self.assertTrue(checkout, suite.scenarios[0]["tasks"])
        self.assertEqual(checkout[0]["mode"], "speculative")

    def test_result_shape_is_reportable(self) -> None:
        harness = Harness(HarnessConfig(speed=60, scenario_names=("noise",)))
        suite = harness.run_suite(self._baseline())
        payload = suite.to_dict()
        self.assertEqual(payload["policy"], "v0_baseline")
        self.assertIn("aggregate", payload)
        self.assertIn("fitness", payload["aggregate"])
        self.assertEqual(payload["scenarios"][0]["scenario"], "noise")


if __name__ == "__main__":
    unittest.main()
