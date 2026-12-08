from __future__ import annotations

import unittest

from evolve_lab.gate import evaluate_gate

from tests.support import suite


class GateTests(unittest.TestCase):
    def test_improving_candidate_passes(self) -> None:
        baseline = suite("base", fitness=500.0, wakeups=10)
        candidate = suite("cand", fitness=520.0, wakeups=6)
        gate = evaluate_gate(baseline, candidate)
        self.assertTrue(gate.passed, gate.summary)
        self.assertGreater(gate.fitness_gain, 0)

    def test_success_regression_rejects(self) -> None:
        baseline = suite("base", fitness=500.0)
        candidate = suite("cand", fitness=520.0, success_count=5, failed=("incident",))
        gate = evaluate_gate(baseline, candidate)
        self.assertFalse(gate.passed)
        failed = {check.name for check in gate.checks if not check.passed}
        self.assertIn("no_success_regression", failed)

    def test_safety_violation_rejects(self) -> None:
        baseline = suite("base", fitness=500.0)
        candidate = suite("cand", fitness=540.0, violations=["chaos: harness error"])
        gate = evaluate_gate(baseline, candidate)
        self.assertFalse(gate.passed)
        failed = {check.name for check in gate.checks if not check.passed}
        self.assertIn("no_safety_violation", failed)

    def test_no_improvement_rejects(self) -> None:
        baseline = suite("base", fitness=500.0)
        candidate = suite("cand", fitness=500.4)
        gate = evaluate_gate(baseline, candidate)
        self.assertFalse(gate.passed)
        failed = {check.name for check in gate.checks if not check.passed}
        self.assertIn("measurable_improvement", failed)

    def test_more_wakeups_rejects(self) -> None:
        baseline = suite("base", fitness=500.0, wakeups=10)
        candidate = suite("cand", fitness=520.0, wakeups=12)
        gate = evaluate_gate(baseline, candidate)
        self.assertFalse(gate.passed)
        failed = {check.name for check in gate.checks if not check.passed}
        self.assertIn("wakeups_not_increased", failed)

    def test_more_success_allows_more_wakeups(self) -> None:
        baseline = suite("base", fitness=500.0, success_count=5, failed=("chaos",))
        candidate = suite("cand", fitness=560.0, success_count=6, wakeups=14)
        gate = evaluate_gate(baseline, candidate)
        self.assertTrue(gate.passed, gate.summary)

    def test_tokens_over_budget_rejects(self) -> None:
        baseline = suite("base", fitness=500.0, tokens=10_000)
        candidate = suite("cand", fitness=520.0, tokens=20_000)
        gate = evaluate_gate(baseline, candidate)
        self.assertFalse(gate.passed)
        failed = {check.name for check in gate.checks if not check.passed}
        self.assertIn("tokens_within_budget", failed)


if __name__ == "__main__":
    unittest.main()
