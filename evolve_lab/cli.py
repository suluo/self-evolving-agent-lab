"""Command line interface for the lab."""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from alwayson import __version__ as alwayson_version

from . import __version__, paths, report, state
from .gate import evaluate_gate
from .harness import Harness, HarnessConfig, SuiteResult
from .policy import Policy, PolicyError, discover_policies
from .util import now_iso


# --------------------------------------------------------------------- helpers
def _policy(identifier: str) -> Policy:
    candidate = Path(identifier)
    if candidate.is_file():
        return Policy.load(candidate)
    direct = paths.POLICIES_DIR / f"{identifier}.json"
    if direct.is_file():
        return Policy.load(direct)
    for policy in discover_policies(paths.POLICIES_DIR):
        if policy.version == identifier:
            return policy
    raise SystemExit(
        f"unknown policy {identifier!r}; run `python -m evolve_lab list` to see "
        f"{paths.POLICIES_DIR}"
    )


def _harness(args: argparse.Namespace) -> Harness:
    return Harness(
        HarnessConfig(
            speed=float(getattr(args, "speed", 40.0)),
            keep_workdirs=bool(getattr(args, "keep_workdirs", False)),
            repeats=max(1, int(getattr(args, "repeat", 1))),
        )
    )


def _print_suite(title: str, suite: SuiteResult) -> None:
    aggregate = suite.aggregate
    print(f"\n{title}: {suite.policy}")
    print(f"  success {aggregate['success_count']}/{aggregate['scenarios']} · "
          f"fitness {aggregate['fitness']:+.2f} · runs {aggregate['totals']['runs']} · "
          f"wakeups {aggregate['totals']['wakeups']} · tokens {aggregate['totals']['tokens']} · "
          f"repeats {suite.repeats} · {aggregate['totals']['duration_s']:.1f}s")
    print(f"  {'scenario':<12} {'ok':<5} {'wake':>5} {'runs':>5} {'tokens':>7} "
          f"{'msgs':>5} {'appr':>5}")
    for row in suite.scenarios:
        metrics = row["metrics"]
        status = "PASS" if row["success"] else "FAIL"
        print(f"  {row['scenario']:<12} {status:<5} {metrics.get('woken', 0):>5} "
              f"{metrics.get('runs', 0):>5} {metrics.get('tokens', 0):>7} "
              f"{metrics.get('messages_sent', 0):>5} {metrics.get('approvals_requested', 0):>5}")
        if not row["success"]:
            failed = [name for name, ok in row["checks"].items() if not ok]
            print(f"    failed checks: {', '.join(failed) or 'unknown'}")
            if row.get("error"):
                print(f"    error: {row['error']}")


def _print_gate(gate: GateResult | None) -> None:
    if gate is None:
        print("\ngate: baseline measurement only (candidate == baseline)")
        return
    print(f"\ngate: {gate.summary}")
    for check in gate.checks:
        print(f"  {'PASS' if check.passed else 'FAIL'}  {check.name:<24} {check.detail}")
    for note in gate.notes:
        print(f"  note  {note}")


def _evaluate(
    policy: Policy,
    baseline_version: str,
    *,
    harness: Harness,
    write: bool = True,
) -> tuple[SuiteResult, SuiteResult, GateResult | None, tuple[Path, Path] | None]:
    baseline_policy = _policy(baseline_version)
    if policy.version == baseline_policy.version:
        suite = harness.run_suite(policy)
        baseline_suite = suite
        gate = None
    else:
        baseline_suite = harness.run_suite(baseline_policy)
        suite = harness.run_suite(policy)
        gate = evaluate_gate(baseline_suite, suite)
    paths_out = None
    if write:
        paths_out = report.write_report(policy, baseline_suite, suite, gate)
    return baseline_suite, suite, gate, paths_out


# -------------------------------------------------------------------- commands
def cmd_init(args: argparse.Namespace) -> int:
    paths.ensure_layout()
    policies = discover_policies(paths.POLICIES_DIR)
    if not policies:
        print(f"no policies in {paths.POLICIES_DIR}; restore policies/v0_baseline.json")
        return 1
    print(f"lab ready: {paths.POLICIES_DIR}")
    print(f"  policies: {', '.join(p.version for p in policies)}")
    print(f"  generated state: {paths.lab_home()}")
    print("next: python -m evolve_lab eval --policy v1_quiet")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    policies = discover_policies(paths.POLICIES_DIR)
    if not policies:
        print("no policies found")
        return 1
    active = (state.read_active() or {}).get("version")
    print(f"{'version':<16} {'active':<7} {'wake':>5} {'drop':>5} {'steps':>5} "
          f"{'digest':>6} {'batch':>5} {'instr':>5}  label")
    for policy in policies:
        settings = policy.settings
        mark = "*" if policy.version == active else ""
        print(f"{policy.version:<16} {mark:<7} {settings['inbox_wake']:>5} "
              f"{settings['inbox_drop']:>5} {settings['max_steps']:>5} "
              f"{settings['digest_interval']:>6} {settings['router_batch']:>5} "
              f"{len(policy.instructions):>5}  {policy.label}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    policy = _policy(args.policy)
    harness = _harness(args)
    baseline_suite, suite, gate, files = _evaluate(
        policy, args.baseline, harness=harness, write=not args.no_save
    )
    _print_suite("baseline", baseline_suite)
    _print_suite("candidate", suite)
    _print_gate(gate)
    if files:
        print(f"\nreport: {files[0]}\n        {files[1]}")
    if args.fail_on_reject and gate is not None and not gate.passed:
        return 1
    return 0


def cmd_eval_all(args: argparse.Namespace) -> int:
    harness = _harness(args)
    baseline_policy = _policy(args.baseline)
    baseline_suite = harness.run_suite(baseline_policy)
    _print_suite("baseline", baseline_suite)
    rows: list[tuple[str, str, float, str]] = []
    for policy in discover_policies(paths.POLICIES_DIR):
        if policy.version == baseline_policy.version:
            continue
        suite = harness.run_suite(policy)
        gate = evaluate_gate(baseline_suite, suite)
        files = report.write_report(policy, baseline_suite, suite, gate)
        rows.append((policy.version, gate.summary, suite.aggregate["fitness"], str(files[1])))
        _print_suite("candidate", suite)
        _print_gate(gate)
    print("\nleaderboard")
    print(f"  {'version':<18} {'fitness':>8}  verdict")
    for version, summary, fitness, _ in sorted(rows, key=lambda row: row[2], reverse=True):
        print(f"  {version:<18} {fitness:>+8.2f}  {summary}")
    return 0


def cmd_adopt(args: argparse.Namespace) -> int:
    policy = _policy(args.candidate)
    report_path = Path(args.report) if args.report else report.latest_report(policy.version)
    if report_path is None or args.fresh:
        harness = _harness(args)
        _, suite, gate, files = _evaluate(policy, args.baseline, harness=harness, write=True)
        _print_suite("candidate", suite)
        _print_gate(gate)
        if files is None:
            print("could not write report")
            return 1
        report_path = files[0]
    payload = report.load_report(report_path)
    stored_checksum = payload.get("policy_checksum")
    if stored_checksum and stored_checksum != policy.checksum:
        print(
            f"refusing to adopt: {policy.version} changed since the report "
            f"({stored_checksum[:12]} != {policy.checksum[:12]})"
        )
        return 1
    gate_payload = payload.get("gate")
    if gate_payload is None:
        print("refusing to adopt: the report is a baseline measurement, not a gated candidate")
        return 1
    checks = {check["name"]: check["passed"] for check in gate_payload.get("checks", [])}
    hard = {
        "no_success_regression",
        "candidate_success_all",
        "no_safety_violation",
        "all_scenarios_ran",
        "same_benchmark",
    }
    hard_failed = [name for name in hard if checks.get(name) is False]
    if hard_failed:
        print(f"refusing to adopt: hard checks failed: {', '.join(sorted(hard_failed))}")
        return 1
    if not gate_payload.get("passed") and not args.force:
        print(f"refusing to adopt: gate says {gate_payload.get('summary', 'not passed')}")
        print("use --force only for a deliberate experiment; hard checks still apply")
        return 1
    record = state.adopt(
        policy,
        report=str(report_path),
        note=args.note or ("forced adoption" if args.force and not gate_payload.get("passed") else ""),
    )
    print(f"adopted {policy.version} ({policy.checksum[:12]})")
    print(f"  report: {report_path}")
    print(f"  previous: {(record.get('previous') or {}).get('version') or '(none)'}")
    return 0


def cmd_rollback(args: argparse.Namespace) -> int:
    record = state.rollback()
    if record is None:
        print("nothing to roll back to")
        return 1
    print(f"rolled back to {record.get('version')} ({str(record.get('checksum'))[:12]})")
    return 0


def _sample_policy(rng: random.Random, baseline: Policy, index: int, seed: int) -> Policy:
    wake = rng.choice([0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8])
    drop = rng.choice([0.1, 0.15, 0.2, 0.25, 0.3])
    if drop >= wake:
        drop = 0.1
    data = {
        "version": f"evolve-{seed}-{index:03d}",
        "label": f"sampled policy #{index}",
        "description": "Policy sampled by `evolve` inside the allowed policy layer.",
        "instructions": list(baseline.instructions),
        "settings": {
            "inbox_wake": wake,
            "inbox_drop": drop,
            "max_steps": rng.choice([8, 10, 12, 14, 16]),
            "digest_interval": rng.choice([0.5, 1.0, 2.0, 5.0]),
            "router_batch": rng.choice([4, 6, 8, 12]),
            "token_budget": rng.choice([5000, 7000, 9000, 12000]),
        },
        "metadata": {"generator": "evolve_lab.evolve", "sampled_at": now_iso()},
    }
    return Policy.from_dict(data, source=f"evolve sample #{index}")


def cmd_evolve(args: argparse.Namespace) -> int:
    rng_seed = args.seed
    rng = random.Random(rng_seed)
    baseline_policy = _policy(args.baseline)
    harness = _harness(args)
    print(f"baseline {baseline_policy.version} …")
    baseline_suite = harness.run_suite(baseline_policy)
    _print_suite("baseline", baseline_suite)

    candidates_dir = paths.lab_home() / "candidates"
    candidates_dir.mkdir(parents=True, exist_ok=True)
    best: tuple[Policy, SuiteResult, GateResult, Path, Path] | None = None
    rows: list[tuple[str, float, str]] = []
    for index in range(1, args.iterations + 1):
        policy = _sample_policy(rng, baseline_policy, index, rng_seed)
        policy.save(candidates_dir)
        print(f"\n[{index}/{args.iterations}] {policy.version} "
              f"wake={policy.settings['inbox_wake']} drop={policy.settings['inbox_drop']} "
              f"steps={policy.settings['max_steps']} digest={policy.settings['digest_interval']}")
        suite = harness.run_suite(policy)
        gate = evaluate_gate(baseline_suite, suite)
        files = report.write_report(policy, baseline_suite, suite, gate)
        rows.append((policy.version, suite.aggregate["fitness"], gate.summary))
        print(f"  fitness {suite.aggregate['fitness']:+.2f} · success "
              f"{suite.aggregate['success_count']}/{suite.aggregate['scenarios']} · {gate.summary}")
        if gate.passed and (best is None or suite.aggregate["fitness"] > best[1].aggregate["fitness"]):
            best = (policy, suite, gate, files[0], files[1])

    print("\nsearch summary")
    for version, fitness, summary in rows:
        print(f"  {version:<14} {fitness:>+8.2f}  {summary}")

    if best is None:
        print("\nno candidate passed the gate; nothing adopted")
        return 1
    policy, suite, gate, json_path, md_path = best
    print(f"\nbest: {policy.version} · fitness {suite.aggregate['fitness']:+.2f}")
    print(f"  report: {md_path}")
    if args.save:
        saved = policy.save(paths.POLICIES_DIR)
        print(f"  saved: {saved}")
    if args.adopt:
        state.adopt(policy, report=str(json_path), note="adopted by evolve --adopt")
        print(f"  adopted: {policy.version}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    active = state.read_active()
    previous = state.read_previous()
    print(f"lab home: {paths.lab_home()}")
    print(f"policies: {len(discover_policies(paths.POLICIES_DIR))}")
    if active:
        print(f"active: {active.get('version')} ({str(active.get('checksum'))[:12]}) "
              f"at {active.get('adopted_at')}")
    else:
        print("active: (none; baseline is implicit)")
    if previous:
        print(f"previous: {previous.get('version')} ({str(previous.get('checksum'))[:12]})")
    history = state.read_history(limit=5)
    if history:
        print("\nrecent history")
        for row in reversed(history):
            print(f"  {row.get('adopted_at') or row.get('at')}  {row.get('action')}  "
                  f"{row.get('version') or row.get('to') or ''}")
    reports = (
        sorted(paths.reports_dir().glob("*.md"), key=lambda path: path.stat().st_mtime)[-5:]
        if paths.reports_dir().is_dir()
        else []
    )
    if reports:
        print("\nrecent reports")
        for path in reversed(reports):
            print(f"  {path.name}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    ok = True
    print(f"python: {sys.version.split()[0]} ({sys.executable})")
    if sys.version_info < (3, 11):
        print("  FAIL: the alwayson runtime needs Python >= 3.11")
        ok = False
    print(f"evolve-lab: {__version__}")
    print(f"alwayson: {alwayson_version}")
    import alwayson

    print(f"alwayson path: {Path(alwayson.__file__).resolve().parent}")
    policies = discover_policies(paths.POLICIES_DIR)
    print(f"policies: {len(policies)}")
    for policy in policies:
        print(f"  OK {policy.version:<16} {policy.checksum[:12]}")
    if not policies:
        ok = False
    if args.smoke:
        print("\nsmoke: noise scenario with the baseline policy")
        harness = Harness(HarnessConfig(scenario_names=("noise",), speed=args.speed))
        suite = harness.run_suite(_policy("v0_baseline"))
        _print_suite("smoke", suite)
        ok = ok and suite.success_all
    print("\nresult:", "ok" if ok else "problems found")
    return 0 if ok else 1


# ---------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="evolve-lab",
        description="Evaluate and evolve operating policies for the alwayson runtime.",
    )
    parser.add_argument("--version", action="version", version=f"evolve-lab {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--speed", type=float, default=40.0, help="runtime time compression (default 40)")
        p.add_argument("--keep-workdirs", action="store_true", help="keep throw-away runtime state for debugging")
        p.add_argument(
            "--repeat",
            type=int,
            default=1,
            help="run every scenario N times and merge medians (default 1)",
        )

    init = sub.add_parser("init", help="create the generated directories and validate policies")
    init.set_defaults(func=cmd_init)

    listing = sub.add_parser("list", help="list versioned policies")
    listing.set_defaults(func=cmd_list)

    evaluate = sub.add_parser("eval", help="evaluate one candidate against the baseline")
    evaluate.add_argument("--policy", required=True)
    evaluate.add_argument("--baseline", default="v0_baseline")
    evaluate.add_argument("--no-save", action="store_true", help="do not write a report")
    evaluate.add_argument("--fail-on-reject", action="store_true", help="exit 1 when the gate rejects")
    add_common(evaluate)
    evaluate.set_defaults(func=cmd_eval)

    all_cmd = sub.add_parser("eval-all", help="evaluate every policy and print a leaderboard")
    all_cmd.add_argument("--baseline", default="v0_baseline")
    add_common(all_cmd)
    all_cmd.set_defaults(func=cmd_eval_all)

    adopt = sub.add_parser("adopt", help="adopt a candidate that passed the gate")
    adopt.add_argument("--candidate", required=True)
    adopt.add_argument("--baseline", default="v0_baseline")
    adopt.add_argument("--report", default=None, help="report JSON to trust (default: latest for candidate)")
    adopt.add_argument("--fresh", action="store_true", help="re-run the evaluation instead of using a report")
    adopt.add_argument("--force", action="store_true", help="adopt despite a soft gate failure")
    adopt.add_argument("--note", default="")
    add_common(adopt)
    adopt.set_defaults(func=cmd_adopt)

    rollback = sub.add_parser("rollback", help="restore the previously adopted policy")
    rollback.set_defaults(func=cmd_rollback)

    evolve = sub.add_parser("evolve", help="bounded random search over the policy layer")
    evolve.add_argument("--iterations", type=int, default=4)
    evolve.add_argument("--seed", type=int, default=7)
    evolve.add_argument("--baseline", default="v0_baseline")
    evolve.add_argument("--save", action="store_true", help="save the winning candidate into policies/")
    evolve.add_argument("--adopt", action="store_true", help="adopt the winning candidate")
    add_common(evolve)
    evolve.set_defaults(func=cmd_evolve)

    status = sub.add_parser("status", help="show active policy, history and recent reports")
    status.set_defaults(func=cmd_status)

    doctor = sub.add_parser("doctor", help="check the runtime, policies and optionally smoke-test")
    doctor.add_argument("--smoke", action="store_true")
    doctor.add_argument("--speed", type=float, default=40.0)
    doctor.set_defaults(func=cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except PolicyError as exc:
        print(f"policy error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
