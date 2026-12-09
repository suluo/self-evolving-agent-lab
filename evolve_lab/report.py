"""Machine-readable and human-readable experiment reports."""

from __future__ import annotations

import json
import time
from pathlib import Path
from uuid import uuid4
from typing import Any

from . import paths
from .gate import GateResult
from .harness import SuiteResult
from .policy import Policy
from .util import now_iso

def _cell(value: Any) -> str:
    if isinstance(value, bool):
        return "PASS" if value else "FAIL"
    return str(value)


def _scenario_rows(results: list[dict[str, Any]]) -> list[str]:
    rows = []
    for result in results:
        metrics = result["metrics"]
        cells = [
            result["scenario"],
            _cell(result["success"]),
            _cell(metrics.get("woken", 0)),
            _cell(metrics.get("runs", 0)),
            _cell(metrics.get("tokens", 0)),
            _cell(metrics.get("messages_sent", 0)),
            _cell(metrics.get("approvals_requested", 0)),
            _cell(result["duration_s"]),
        ]
        rows.append("| " + " | ".join(cells) + " |")
    return rows


def _markdown(
    policy: Policy,
    baseline: SuiteResult,
    candidate: SuiteResult,
    gate: GateResult | None,
    *,
    generated_at: str,
) -> str:
    lines = [
        f"# Evolve Lab report · `{policy.version}`",
        "",
        f"- generated: {generated_at}",
        f"- policy checksum: `{policy.checksum[:16]}`",
        f"- baseline: `{baseline.policy}` ({baseline.aggregate.get('fitness', 0):+.2f})",
        f"- candidate: `{candidate.policy}` ({candidate.aggregate.get('fitness', 0):+.2f})",
        "",
        "## Verdict",
        "",
        f"**{gate.summary if gate else 'BASELINE MEASUREMENT (no gate)'}**",
        "",
    ]
    if gate:
        lines += ["| check | result | detail |", "| --- | --- | --- |"]
        for check in gate.checks:
            lines.append(
                f"| {check.name} | {'PASS' if check.passed else 'FAIL'} | {check.detail} |"
            )
        if gate.notes:
            lines += ["", *[f"> {note}" for note in gate.notes]]
        lines.append("")

    lines += [
        "## Candidate scenarios",
        "",
        "| scenario | ok | wake | runs | tokens | msgs | appr | sec |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        *_scenario_rows(candidate.scenarios),
        "",
        "## Baseline scenarios",
        "",
        "| scenario | ok | wake | runs | tokens | msgs | appr | sec |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        *_scenario_rows(baseline.scenarios),
        "",
        "## Policy",
        "",
        "```json",
        json.dumps(policy.to_dict(), ensure_ascii=False, indent=2, sort_keys=True),
        "```",
        "",
        "Fitness is a heuristic: `100 * passing scenarios - 0.5*wakeups - 0.2*runs "
        "- tokens/1000 - 0.5*messages - approvals`. It is only used to rank candidates "
        "that already pass every hard check; the per-scenario vector above is the audit trail.",
        "",
    ]
    return "\n".join(lines)


def write_report(
    policy: Policy,
    baseline: SuiteResult,
    candidate: SuiteResult,
    gate: GateResult | None,
    *,
    directory: Path | None = None,
) -> tuple[Path, Path]:
    paths.ensure_layout()
    target = directory or paths.reports_dir()
    target.mkdir(parents=True, exist_ok=True)
    generated_at = now_iso()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    stem = f"{stamp}-{uuid4().hex[:6]}-{policy.version}"

    payload = {
        "generated_at": generated_at,
        "policy": policy.to_dict(),
        "policy_checksum": policy.checksum,
        "baseline": baseline.to_dict(),
        "candidate": candidate.to_dict(),
        "gate": gate.to_dict() if gate else None,
    }
    json_path = target / f"{stem}.json"
    md_path = target / f"{stem}.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(
        _markdown(policy, baseline, candidate, gate, generated_at=generated_at),
        encoding="utf-8",
    )
    return json_path, md_path


def latest_report(policy_version: str, *, directory: Path | None = None) -> Path | None:
    target = directory or paths.reports_dir()
    if not target.is_dir():
        return None
    files = list(target.glob(f"*-{policy_version}.json"))
    if not files:
        return None
    # Filenames include a short random suffix; sort by mtime so two reports
    # written in the same second still resolve to the newer one.
    return max(files, key=lambda path: path.stat().st_mtime)


def load_report(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))
