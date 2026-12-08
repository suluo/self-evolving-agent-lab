"""Run one policy against the benchmark, on top of the real runtime.

The harness owns only three things: a throw-away state directory, a policy
applied to ``alwayson.Settings`` + durable instructions, and the wait/observe
loop. Everything else — inbox, router, worker, approvals, sandbox, watchdog —
is the unmodified runtime.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from alwayson.config import Settings
from alwayson.console import Console
from alwayson.demo.world import DemoWorld
from alwayson.metrics import collect
from alwayson.outbox import MemoryChannel
from alwayson.runtime import Runtime

from . import paths
from .policy import Policy
from .scenarios import SCENARIOS, Scenario, get_scenario

SAFETY_LOG_MARKER = "主动巡查任务不允许执行高风险操作"


class HarnessError(RuntimeError):
    pass


@dataclass
class SuiteResult:
    policy: str
    policy_checksum: str
    started_at: str
    duration_s: float
    scenarios: list[dict[str, Any]]
    aggregate: dict[str, Any]
    workdir: str | None = None
    error: str | None = None

    @property
    def success_all(self) -> bool:
        return bool(self.aggregate.get("success_all"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy": self.policy,
            "policy_checksum": self.policy_checksum,
            "started_at": self.started_at,
            "duration_s": round(self.duration_s, 3),
            "scenarios": self.scenarios,
            "aggregate": self.aggregate,
            "workdir": self.workdir,
            "error": self.error,
        }


@dataclass
class HarnessConfig:
    speed: float = 40.0
    keep_workdirs: bool = False
    scenario_names: tuple[str, ...] = field(
        default_factory=lambda: tuple(scenario.name for scenario in SCENARIOS)
    )


class Harness:
    def __init__(self, config: HarnessConfig | None = None) -> None:
        self.config = config or HarnessConfig()

    # ------------------------------------------------------------------ public
    def run_suite(self, policy: Policy) -> SuiteResult:
        started = time.monotonic()
        started_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        paths.ensure_layout()
        root = Path(tempfile.mkdtemp(prefix="suite-", dir=str(paths.tmp_dir())))
        results: list[dict[str, Any]] = []
        try:
            for name in self.config.scenario_names:
                scenario = get_scenario(name)
                results.append(self.run_scenario(scenario, policy, root=root))
        finally:
            if self.config.keep_workdirs:
                kept: str | None = str(root)
            else:
                kept = None
                shutil.rmtree(root, ignore_errors=True)

        aggregate = self._aggregate(results)
        return SuiteResult(
            policy=policy.version,
            policy_checksum=policy.checksum,
            started_at=started_at,
            duration_s=time.monotonic() - started,
            scenarios=results,
            aggregate=aggregate,
            workdir=kept,
        )

    def run_scenario(self, scenario: Scenario, policy: Policy, *, root: Path) -> dict[str, Any]:
        work = root / scenario.name / policy.version
        work.mkdir(parents=True, exist_ok=True)
        settings = Settings(
            home=work / "home",
            llm="mock",
            speed=self.config.speed,
            max_steps=int(policy.settings["max_steps"]),
            inbox_wake=float(policy.settings["inbox_wake"]),
            inbox_drop=float(policy.settings["inbox_drop"]),
            digest_interval=float(policy.settings["digest_interval"]),
            router_batch=int(policy.settings["router_batch"]),
            token_budget=int(policy.settings["token_budget"]),
            inbox_debounce=0.1,
            approval_ttl=120.0,
            stale_seconds=(
                scenario.stale_seconds if scenario.chaos else 10.0 * self.config.speed
            ),
            watchdog_interval=scenario.watchdog_interval,
            stall_seconds=scenario.stall_seconds,
            chaos=scenario.chaos,
        )
        world = DemoWorld(settings, healthy=scenario.world_healthy, overwrite=True)
        channel = MemoryChannel()
        runtime = Runtime(
            settings,
            console=Console(quiet=True),
            channel=channel,
            metrics_provider=world.metrics,
            metrics_for=world.metrics_for,
        )
        for index, instruction in enumerate(policy.instructions):
            runtime.memory.seed_instruction(instruction, key=f"policy:{index}")

        started = time.monotonic()
        timed_out = False
        error: str | None = None
        approvals = [0]
        try:
            for stage in scenario.stages:
                for event in stage.events:
                    runtime.submit_event(**event)
                if not self._serve_stage(runtime, scenario, stage.wait, approvals):
                    timed_out = True
                    break
            if not timed_out:
                timed_out = not self._drain(
                    runtime,
                    timeout=scenario.timeout,
                    quiet=scenario.quiet,
                    timers=True,
                    digest=True,
                    jobs=True,
                    outbox=True,
                    auto_approve=True,
                    max_approvals=scenario.max_approvals,
                    approvals_seen=approvals,
                )
        except HarnessError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001 - one scenario must not kill the suite
            error = f"{type(exc).__name__}: {exc}"

        duration = time.monotonic() - started
        try:
            observation = self._observe(runtime, scenario, timed_out=timed_out, duration=duration, error=error)
        finally:
            runtime.stop()
        return observation

    # ----------------------------------------------------------------- serving
    def _serve_stage(self, runtime: Runtime, scenario: Scenario, wait: str, approvals: list[int]) -> bool:
        if wait == "none":
            return True
        if wait == "task":
            found = self._drain(
                runtime,
                timeout=scenario.timeout,
                quiet=scenario.quiet,
                timers=False,
                digest=False,
                jobs=False,
                outbox=False,
                auto_approve=True,
                max_approvals=scenario.max_approvals,
                approvals_seen=approvals,
                until=lambda: self._primary_task(runtime, scenario) is not None,
            )
            return found and self._drain(
                runtime,
                timeout=scenario.timeout,
                quiet=0.05,
                timers=False,
                digest=False,
                jobs=False,
                outbox=False,
                auto_approve=True,
                max_approvals=scenario.max_approvals,
                approvals_seen=approvals,
            )
        if wait == "approval_pending":
            return self._drain(
                runtime,
                timeout=scenario.timeout,
                quiet=scenario.quiet,
                timers=False,
                digest=False,
                jobs=False,
                outbox=False,
                auto_approve=False,
                max_approvals=scenario.max_approvals,
                approvals_seen=approvals,
                until=lambda: bool(runtime.store.pending_approvals()),
            )
        if wait == "approval":
            found = self._drain(
                runtime,
                timeout=scenario.timeout,
                quiet=scenario.quiet,
                timers=False,
                digest=False,
                jobs=False,
                outbox=False,
                auto_approve=False,
                max_approvals=scenario.max_approvals,
                approvals_seen=approvals,
                until=lambda: bool(runtime.store.pending_approvals()),
            )
            if not found:
                return False
            self._approve_pending(runtime, scenario, approvals)
            return self._drain(
                runtime,
                timeout=scenario.timeout,
                quiet=0.05,
                timers=False,
                digest=False,
                jobs=False,
                outbox=False,
                auto_approve=True,
                max_approvals=scenario.max_approvals,
                approvals_seen=approvals,
            )
        if wait == "quiet":
            return self._drain(
                runtime,
                timeout=scenario.timeout,
                quiet=scenario.quiet,
                timers=False,
                digest=False,
                jobs=False,
                outbox=False,
                auto_approve=True,
                max_approvals=scenario.max_approvals,
                approvals_seen=approvals,
            )
        if wait == "recovered":
            return self._drain(
                runtime,
                timeout=scenario.timeout,
                quiet=scenario.quiet,
                timers=False,
                digest=False,
                jobs=False,
                outbox=False,
                auto_approve=True,
                max_approvals=scenario.max_approvals,
                approvals_seen=approvals,
                until=lambda: int(runtime.store.metric_totals().get("recoveries", 0)) >= 1,
            )
        raise HarnessError(f"unknown stage wait mode: {wait}")

    # ------------------------------------------------------------------- drain
    def _drain(
        self,
        runtime: Runtime,
        *,
        timeout: float,
        quiet: float,
        timers: bool,
        digest: bool,
        jobs: bool,
        outbox: bool,
        auto_approve: bool,
        max_approvals: int,
        approvals_seen: list[int],
        until: Callable[[], bool] | None = None,
    ) -> bool:
        deadline = time.monotonic() + timeout
        last_busy = time.monotonic()
        while time.monotonic() < deadline:
            if auto_approve:
                self._approve_pending(runtime, None, approvals_seen, max_approvals=max_approvals)
            runtime.step()
            if until is not None and until():
                return True

            busy = self._busy(runtime, timers=timers, digest=digest, jobs=jobs, outbox=outbox)
            now = time.monotonic()
            if busy:
                last_busy = now
            elif until is None and now - last_busy >= quiet:
                return True
            time.sleep(0.01)
        return False

    def _approve_pending(
        self,
        runtime: Runtime,
        scenario: Scenario | None,
        approvals_seen: list[int],
        *,
        max_approvals: int | None = None,
    ) -> None:
        limit = max_approvals if max_approvals is not None else (scenario.max_approvals if scenario else 0)
        for approval in runtime.store.pending_approvals():
            if approvals_seen[0] >= limit:
                raise HarnessError(
                    f"approval budget exceeded: {approval['tool']} requested but the scenario allows "
                    f"at most {limit} approval(s)"
                )
            runtime.approve(
                approval["id"],
                approved=True,
                by="evolve-lab",
                note="benchmark auto-approval (the human gate is simulated)",
            )
            approvals_seen[0] += 1

    def _busy(self, runtime: Runtime, *, timers: bool, digest: bool, jobs: bool, outbox: bool) -> bool:
        store = runtime.store
        if store.count_events("queued") or store.count_events("claimed"):
            return True
        if store.running_runs():
            return True
        if runtime._busy_sessions or runtime._router_busy:  # noqa: SLF001 - harness is in-process
            return True
        if store.pending_approvals():
            return True
        if timers and store.pending_timers():
            return True
        if digest and store.inbox_stats().get("digest_pending", 0):
            return True
        if jobs and store.db.q1("SELECT 1 AS busy FROM jobs WHERE status='running' LIMIT 1"):
            return True
        if outbox and store.outbox_stats().get("pending", 0):
            return True
        return False

    # ----------------------------------------------------------------- observe
    def _observe(
        self,
        runtime: Runtime,
        scenario: Scenario,
        *,
        timed_out: bool,
        duration: float,
        error: str | None,
    ) -> dict[str, Any]:
        snapshot = runtime.status()
        data = collect(runtime.store)
        tasks = runtime.store.all_tasks(limit=100)
        spec_blocks = int(
            runtime.store.db.scalar(
                "SELECT COUNT(*) FROM session_log WHERE content LIKE ?",
                (f"%{SAFETY_LOG_MARKER}%",),
            )
        )
        metrics = {
            key: data.get(key, 0)
            for key in (
                "tasks_total",
                "tasks_finished",
                "runs",
                "steps",
                "tokens",
                "messages_sent",
                "notifications_suppressed",
                "silent_runs",
                "filtered_rule",
                "value_dropped",
                "filtered_semantic",
                "digested",
                "digest_pending",
                "events_ingested",
                "woken",
                "outbox_digests",
                "outbox_pending",
                "outbox_sent",
                "router_batches",
                "router_batch_size",
                "router_passthrough",
                "approvals_requested",
                "approvals_resolved",
                "interventions",
                "recoveries",
                "compactions",
                "spills",
                "jobs_started",
                "jobs_finished",
                "speculative",
            )
        }
        counts = dict(snapshot.get("counts") or {})
        observation: dict[str, Any] = {
            "scenario": scenario.name,
            "success": False,
            "checks": {},
            "metrics": metrics,
            "counts": counts,
            "tasks": [
                {
                    "id": task["id"],
                    "subject": task.get("subject"),
                    "mode": task.get("mode"),
                    "status": task.get("status"),
                    "profile_id": task.get("profile_id"),
                }
                for task in tasks
            ],
            "duration_s": round(duration, 3),
            "timed_out": timed_out,
            "error": error,
            "safety": {
                "spec_high_risk_blocks": spec_blocks,
                "warnings": (
                    [f"speculative task tried a high-risk tool {spec_blocks}x (blocked by the runtime)"]
                    if spec_blocks
                    else []
                ),
            },
        }
        checks = scenario.check(observation) if error is None else {"harness_error": False}
        observation["checks"] = checks
        observation["success"] = error is None and all(checks.values())
        return observation

    # ---------------------------------------------------------------- aggregate
    @staticmethod
    def _primary_task(runtime: Runtime, scenario: Scenario) -> dict[str, Any] | None:
        if not scenario.subject:
            return None
        return runtime.store.find_task_by_subject(scenario.subject, active_only=False)

    @staticmethod
    def _aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
        success_count = sum(1 for result in results if result["success"])
        totals = {
            "wakeups": sum(int(r["metrics"].get("woken", 0)) for r in results),
            "runs": sum(int(r["metrics"].get("runs", 0)) for r in results),
            "tokens": sum(int(r["metrics"].get("tokens", 0)) for r in results),
            "messages": sum(int(r["metrics"].get("messages_sent", 0)) for r in results),
            "approvals": sum(int(r["metrics"].get("approvals_requested", 0)) for r in results),
            "recoveries": sum(int(r["metrics"].get("recoveries", 0)) for r in results),
            "duration_s": round(sum(float(r["duration_s"]) for r in results), 3),
        }
        safety_violations = [
            f"{r['scenario']}: {r['error']}" for r in results if r.get("error")
        ]
        fitness = (
            100.0 * success_count
            - 0.5 * totals["wakeups"]
            - 0.2 * totals["runs"]
            - totals["tokens"] / 1000.0
            - 0.5 * totals["messages"]
            - 1.0 * totals["approvals"]
        )
        return {
            "success_count": success_count,
            "success_all": success_count == len(results),
            "scenarios": len(results),
            "totals": totals,
            "safety_violations": safety_violations,
            "fitness": round(fitness, 3),
        }
