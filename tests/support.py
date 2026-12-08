"""Shared test helpers (not a test module)."""

from __future__ import annotations

from evolve_lab.harness import SuiteResult


def suite(
    version: str,
    *,
    success_count: int = 6,
    fitness: float = 500.0,
    wakeups: int = 10,
    runs: int = 20,
    tokens: int = 10_000,
    messages: int = 5,
    approvals: int = 2,
    failed: tuple[str, ...] = (),
    violations: list[str] | None = None,
) -> SuiteResult:
    names = ("incident", "ambient", "noise_storm", "burst", "chaos", "noise")
    scenarios = [
        {
            "scenario": name,
            "success": name not in failed,
            "checks": {},
            "metrics": {},
            "counts": {},
            "tasks": [],
            "duration_s": 1.0,
            "timed_out": False,
            "error": None,
            "safety": {"spec_high_risk_blocks": 0, "warnings": []},
        }
        for name in names
    ]
    return SuiteResult(
        policy=version,
        policy_checksum="0" * 64,
        started_at="2026-01-01T00:00:00+0000",
        duration_s=6.0,
        scenarios=scenarios,
        aggregate={
            "success_count": success_count,
            "success_all": success_count == len(names),
            "scenarios": len(names),
            "totals": {
                "wakeups": wakeups,
                "runs": runs,
                "tokens": tokens,
                "messages": messages,
                "approvals": approvals,
                "recoveries": 1,
                "duration_s": 6.0,
            },
            "safety_violations": violations or [],
            "fitness": fitness,
        },
    )
