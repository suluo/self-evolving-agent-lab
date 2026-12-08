from __future__ import annotations

import unittest

from evolve_lab.scenarios import SCENARIOS, Wait, get_scenario


class ScenarioTests(unittest.TestCase):
    def test_names_are_unique(self) -> None:
        names = [scenario.name for scenario in SCENARIOS]
        self.assertEqual(len(names), len(set(names)))

    def test_every_scenario_has_events_and_a_check(self) -> None:
        for scenario in SCENARIOS:
            events = [event for stage in scenario.stages for event in stage.events]
            self.assertTrue(events, scenario.name)
            self.assertTrue(callable(scenario.check), scenario.name)
            self.assertGreater(scenario.timeout, 0)

    def test_primary_subjects(self) -> None:
        subjects = {scenario.name: scenario.subject for scenario in SCENARIOS}
        self.assertEqual(subjects["incident"], "checkout-api")
        self.assertEqual(subjects["ambient"], "checkout-api")
        self.assertIsNone(subjects["noise"])

    def test_unknown_scenario_raises(self) -> None:
        with self.assertRaises(KeyError):
            get_scenario("not-a-scenario")

    def test_stage_wait_modes_are_typed(self) -> None:
        for scenario in SCENARIOS:
            for stage in scenario.stages:
                self.assertIsInstance(stage.wait, Wait)


if __name__ == "__main__":
    unittest.main()
