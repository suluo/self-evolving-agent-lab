"""The adoption gate: the only place that can say "this candidate is better".

The gate is deliberately lexicographic and conservative:

1. every benchmark scenario must still pass (no success regression);
2. there must be no harness/safety violation;
3. the candidate must beat the baseline on the composite fitness, which
   rewards success and penalises attention (wakeups, messages, tokens).

A candidate is never compared on a single number alone; the report keeps the
full per-scenario vector so a human can audit *why* it won.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .harness import SuiteResult


@dataclass
class Check:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


@dataclass
class GateResult:
    passed: bool
    checks: list[Check]
    summary: str
    baseline_fitness: float
    candidate_fitness: float
    fitness_gain: float
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "summary": self.summary,
            "baseline_fitness": self.baseline_fitness,
            "candidate_fitness": self.candidate_fitness,
            "fitness_gain": self.fitness_gain,
            "checks": [check.to_dict() for check in self.checks],
            "notes": self.notes,
        }


def evaluate_gate(
    baseline: SuiteResult,
    candidate: SuiteResult,
    *,
    min_fitness_gain: float = 0.5,
    min_wakeup_reduction: float = 0.0,
) -> GateResult:
    checks: list[Check] = []
    notes: list[str] = []

    base_scenarios = {row["scenario"]: row for row in baseline.scenarios}
    cand_scenarios = {row["scenario"]: row for row in candidate.scenarios}
    same_scenarios = set(base_scenarios) == set(cand_scenarios)

    checks.append(
        Check(
            "same_benchmark",
            same_scenarios,
            f"baseline={sorted(base_scenarios)} candidate={sorted(cand_scenarios)}",
        )
    )

    missing = sorted(set(base_scenarios) - set(cand_scenarios))
    checks.append(
        Check("all_scenarios_ran", not missing and not candidate.error, candidate.error or "ok")
    )

    regressions = [
        name
        for name in sorted(cand_scenarios)
        if base_scenarios.get(name, {}).get("success") and not cand_scenarios[name]["success"]
    ]
    checks.append(
        Check(
            "no_success_regression",
            not regressions,
            "no regressions" if not regressions else f"regressed: {', '.join(regressions)}",
        )
    )
    checks.append(
        Check(
            "candidate_success_all",
            candidate.success_all,
            f"{candidate.aggregate['success_count']}/{candidate.aggregate['scenarios']} scenarios pass",
        )
    )

    violations = candidate.aggregate.get("safety_violations") or []
    checks.append(
        Check(
            "no_safety_violation",
            not violations,
            "clean" if not violations else "; ".join(violations),
        )
    )

    base_success = int(baseline.aggregate.get("success_count", 0))
    cand_success = int(candidate.aggregate.get("success_count", 0))
    success_improved = cand_success > base_success

    base_wakeups = int(baseline.aggregate.get("totals", {}).get("wakeups", 0))
    cand_wakeups = int(candidate.aggregate.get("totals", {}).get("wakeups", 0))
    if not success_improved:
        ok = cand_wakeups <= base_wakeups - min_wakeup_reduction
        checks.append(
            Check(
                "wakeups_not_increased",
                ok,
                f"baseline={base_wakeups} candidate={cand_wakeups}",
            )
        )
    else:
        notes.append("candidate improved success, so a wakeup increase is allowed by the gate")

    base_tokens = int(baseline.aggregate.get("totals", {}).get("tokens", 0))
    cand_tokens = int(candidate.aggregate.get("totals", {}).get("tokens", 0))
    if not success_improved:
        allow = int(base_tokens * 1.15) + 500
        checks.append(
            Check(
                "tokens_within_budget",
                cand_tokens <= allow,
                f"baseline={base_tokens} candidate={cand_tokens} allowed<={allow}",
            )
        )

    gain = round(float(candidate.aggregate.get("fitness", 0.0)) - float(baseline.aggregate.get("fitness", 0.0)), 3)
    checks.append(
        Check(
            "measurable_improvement",
            gain >= min_fitness_gain,
            f"fitness gain {gain:+.2f} (required >= {min_fitness_gain:+.2f})",
        )
    )

    passed = all(check.passed for check in checks)
    if passed:
        summary = f"ADOPT: fitness {gain:+.2f}, success {cand_success}/{candidate.aggregate['scenarios']}"
    else:
        failed = [check.name for check in checks if not check.passed]
        summary = f"REJECT: {', '.join(failed)}"
    return GateResult(
        passed=passed,
        checks=checks,
        summary=summary,
        baseline_fitness=float(baseline.aggregate.get("fitness", 0.0)),
        candidate_fitness=float(candidate.aggregate.get("fitness", 0.0)),
        fitness_gain=gain,
        notes=notes,
    )
