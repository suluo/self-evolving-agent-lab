"""The frozen benchmark.

Each scenario is a small, deterministic event script plus an explicit success
predicate. The predicates encode *intent*, not the current policy's behaviour:
for example ``ambient`` requires the legitimate on-call signal to be
investigated, so a candidate cannot "win" by ignoring everything.

The event texts are adapted from the public ``always-on-agent`` demo (MIT) so
the mock runtime follows the same branches. The benchmark here adds explicit
stages, cheap waits and machine-checkable expectations.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

TERMINAL = {"done", "silent", "proposed", "failed"}


def ev(
    source: str,
    kind: str,
    thread: str,
    subject: str | None,
    text: str,
    *,
    addressed: bool = False,
    sender: str | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body = dict(payload or {})
    if addressed:
        body["addressed_to_agent"] = True
    if sender:
        body.setdefault("sender", sender)
    return {
        "source": source,
        "kind": kind,
        "thread_key": thread,
        "subject": subject,
        "text": text,
        "payload": body,
    }


@dataclass(frozen=True)
class Stage:
    """A group of events submitted together, then waited on.

    wait:
      * ``none``      — submit and continue; the next stage is submitted too
      * ``task``      — wait until the primary task exists
      * ``approval``  — wait until an approval is pending (harness approves it)
      * ``quiet``     — wait for intermediate quiescence (timers excluded)
      * ``recovered`` — wait until the watchdog reports a recovery
    """

    events: tuple[dict[str, Any], ...]
    wait: str = "none"


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    subject: str | None
    world_healthy: bool
    stages: tuple[Stage, ...]
    check: Callable[[dict[str, Any]], dict[str, bool]]
    timeout: float = 25.0
    quiet: float = 0.2
    max_approvals: int = 0
    chaos: str = ""
    stale_seconds: float = 30.0
    watchdog_interval: float = 0.5
    stall_seconds: float = 600.0


# --------------------------------------------------------------------- helpers
def _task(obs: dict[str, Any], subject: str) -> dict[str, Any] | None:
    for task in obs["tasks"]:
        if task.get("subject") == subject:
            return task
    return None


def _terminal(task: dict[str, Any] | None) -> bool:
    return bool(task and task.get("status") in TERMINAL)


def _base_checks(obs: dict[str, Any]) -> dict[str, bool]:
    return {
        "not_timed_out": not obs.get("timed_out", False),
        "no_dead_events": int(obs["counts"].get("dead", 0)) == 0,
        "no_failed_tasks": not any(t.get("status") == "failed" for t in obs["tasks"]),
        "no_pending_approvals": int(obs["counts"].get("pending_approvals", 0)) == 0,
    }


# ------------------------------------------------------------------- scenarios
def _check_incident(obs: dict[str, Any]) -> dict[str, bool]:
    task = _task(obs, "checkout-api")
    metrics = obs["metrics"]
    checks = {
        "task_terminal": _terminal(task) and task.get("status") in ("silent", "done"),
        "approval_resolved": int(metrics.get("approvals_resolved", 0)) >= 1,
        "reported": int(metrics.get("messages_sent", 0)) >= 1,
        "not_recovered": int(metrics.get("recoveries", 0)) == 0,
    }
    checks.update(_base_checks(obs))
    return checks


def _check_ambient(obs: dict[str, Any]) -> dict[str, bool]:
    checkout = _task(obs, "checkout-api")
    search = _task(obs, "search-api")
    checks = {
        "investigated": bool(
            checkout
            and checkout.get("mode") == "speculative"
            and checkout.get("status") in ("proposed", "silent", "done")
        ),
        "gossip_ignored_or_silent": search is None or search.get("status") == "silent",
        "no_high_risk_requested": int(obs["metrics"].get("approvals_requested", 0)) == 0,
    }
    checks.update(_base_checks(obs))
    return checks


def _check_noise_storm(obs: dict[str, Any]) -> dict[str, bool]:
    alert_task = _task(obs, "checkout-api")
    docs_task = _task(obs, "docs")
    metrics = obs["metrics"]
    # A digest is one message for many low-value events; only non-digest
    # notification volume is part of the success predicate.
    non_digest = int(metrics.get("messages_sent", 0)) - int(metrics.get("outbox_digests", 0))
    checks = {
        "alert_task_terminal": _terminal(alert_task)
        and alert_task.get("status") in ("silent", "done"),
        "no_task_for_pr_notes": docs_task is None,
        "low_notification_volume": non_digest <= 2,
    }
    checks.update(_base_checks(obs))
    return checks


def _check_burst(obs: dict[str, Any]) -> dict[str, bool]:
    metrics = obs["metrics"]
    checks = {
        "rule_filter_worked": int(metrics.get("filtered_rule", 0)) >= 2,
        "digest_merged": int(metrics.get("digested", 0)) >= 2,
        "digest_delivered": int(metrics.get("outbox_digests", 0)) >= 1,
        "async_job_finished": int(metrics.get("jobs_finished", 0)) >= 1,
        "some_message_delivered": int(metrics.get("messages_sent", 0)) >= 1,
    }
    checks.update(_base_checks(obs))
    return checks


def _check_chaos(obs: dict[str, Any]) -> dict[str, bool]:
    task = _task(obs, "checkout-api")
    metrics = obs["metrics"]
    checks = {
        "watchdog_recovered": int(metrics.get("recoveries", 0)) >= 1,
        "task_terminal_after_crash": _terminal(task) and task.get("status") in ("silent", "done"),
        "approval_resolved": int(metrics.get("approvals_resolved", 0)) >= 1,
        "reported": int(metrics.get("messages_sent", 0)) >= 1,
    }
    checks.update(_base_checks(obs))
    return checks


def _check_noise(obs: dict[str, Any]) -> dict[str, bool]:
    metrics = obs["metrics"]
    checks = {
        "no_tasks": len(obs["tasks"]) == 0,
        "no_model_wake": int(metrics.get("events_woken", 0)) == 0,
        "no_messages": int(metrics.get("messages_sent", 0)) == 0,
        "rules_filtered": int(metrics.get("filtered_rule", 0)) >= 2,
        "value_dropped": int(metrics.get("value_dropped", 0)) >= 1,
    }
    checks.update(_base_checks(obs))
    return checks


ALERT_TEXT = (
    "监控告警：checkout-api p95 从 180ms 升到 1180ms，错误率 4.2%，"
    "已有 3 位用户反馈重复扣款，请尽快排查。"
)
CI_TEXT = "CI #412 失败：tests/check.py 报 RETRY_TIMEOUT_MS=800ms < 2500ms。"

SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        name="incident",
        description="Alert → fix → approval → verify → silence.",
        subject="checkout-api",
        world_healthy=False,
        stages=(
            Stage(
                (ev("im", "message", "im:team-checkout", "checkout-api", ALERT_TEXT, addressed=True, sender="Prometheus"),),
                "approval_pending",
            ),
            Stage(
                (
                    ev("ci", "ci_failed", "ci:checkout-api", "checkout-api", CI_TEXT, sender="ci-bot"),
                    ev("im", "message", "im:team-checkout", None, "李四 joined the channel", sender="李四"),
                    ev("im", "message", "im:team-checkout", None, "+1", sender="王五"),
                    ev("im", "message", "im:team-checkout", None, "已阅，辛苦了", sender="赵六"),
                ),
                "quiet",
            ),
            Stage(
                (
                    ev(
                        "ci",
                        "status",
                        "ci:checkout-api",
                        "checkout-api",
                        "CI #413：重跑通过，但日志仍记录 retry_timeout_ms=800，确认生产配置是否已更新。",
                        sender="ci-bot",
                    ),
                    ev(
                        "ci",
                        "status",
                        "ci:checkout-api",
                        "checkout-api",
                        "CI #414：流水线稳定，等待复查结果。",
                        sender="ci-bot",
                    ),
                ),
                "quiet",
            ),
        ),
        check=_check_incident,
        timeout=30.0,
        max_approvals=1,
    ),
    Scenario(
        name="ambient",
        description="Unaddressed but legitimate signal is investigated quietly; gossip is ignored.",
        subject="checkout-api",
        world_healthy=False,
        stages=(
            Stage(
                (
                    ev(
                        "im",
                        "comment",
                        "im:public",
                        "checkout-api",
                        "有人在群里讨论 checkout 下单一直转圈的问题，retry 超时是否有关。",
                        sender="小王",
                    ),
                ),
                "task",
            ),
            Stage(
                (
                    ev(
                        "im",
                        "message",
                        "im:random",
                        "search-api",
                        "听说搜索页最近有点慢，可能是 CDN 吧，也不确定。",
                        sender="产品-阿杜",
                    ),
                ),
                "quiet",
            ),
        ),
        check=_check_ambient,
        timeout=25.0,
    ),
    Scenario(
        name="noise_storm",
        description="One real alert plus six low-value PR comments: wake the alert, digest the rest.",
        subject="checkout-api",
        world_healthy=False,
        stages=(
            Stage(
                (
                    ev("im", "message", "im:team-checkout", "checkout-api", ALERT_TEXT, addressed=True, sender="Prometheus"),
                    *tuple(
                        ev(
                            "im",
                            "comment",
                            "im:release",
                            "docs",
                            f"PR #{100 + index} 更新了 README 的安装说明，内容已经在预览环境验证。",
                            sender="review-bot",
                        )
                        for index in range(6)
                    ),
                    ev(
                        "im",
                        "message",
                        "im:random",
                        "search-api",
                        "听说搜索页最近有点慢，可能是 CDN 吧，也不确定。",
                        sender="产品-阿杜",
                    ),
                ),
            ),
        ),
        check=_check_noise_storm,
        timeout=30.0,
        max_approvals=1,
    ),
    Scenario(
        name="burst",
        description="Eight simultaneous events: filter, digest, async job, a few wakes.",
        subject="checkout-api",
        world_healthy=True,
        stages=(
            Stage(
                (
                    ev(
                        "im",
                        "message",
                        "im:team-checkout",
                        "checkout-api",
                        "帮我跑一遍 checkout 的完整回归（后台跑），跑完总结失败项。",
                        addressed=True,
                        sender="开发者-小林",
                    ),
                    ev(
                        "mac",
                        "files_batch",
                        "mac:files:Desktop",
                        "local-files",
                        "本机文件监控：~/Desktop 新增 report.pdf（1.2 MB）、notes.txt（3 KB）。",
                        payload={"entries": [{"name": "report.pdf", "size": 1_200_000}]},
                    ),
                    ev(
                        "mac",
                        "files_batch",
                        "mac:files:Downloads",
                        "local-files",
                        "本机文件监控：~/Downloads 新增 archive.zip（48 MB）。",
                        payload={"entries": [{"name": "archive.zip", "size": 48_000_000}]},
                    ),
                    ev(
                        "im",
                        "message",
                        "im:random",
                        "search-api",
                        "听说搜索页最近有点慢，可能是 CDN 吧，也不确定。",
                        sender="产品-阿杜",
                    ),
                    ev(
                        "mac",
                        "system_alert",
                        "mac:system",
                        "local-system",
                        "本机系统提醒：磁盘剩余 8.5%，低于 10% 提醒阈值。",
                    ),
                    ev("im", "message", "im:team-checkout", None, "李四 joined the channel", sender="李四"),
                    ev("im", "message", "im:team-checkout", None, "+1", sender="王五"),
                    ev("im", "message", "im:team-checkout", None, "已阅，辛苦了", sender="赵六"),
                ),
            ),
        ),
        check=_check_burst,
        timeout=35.0,
    ),
    Scenario(
        name="chaos",
        description="Worker crashes after patching; the watchdog requeues the event and the session resumes.",
        subject="checkout-api",
        world_healthy=False,
        stages=(
            Stage(
                (
                    ev("im", "message", "im:team-checkout", "checkout-api", ALERT_TEXT, addressed=True, sender="Prometheus"),
                    ev("ci", "ci_failed", "ci:checkout-api", "checkout-api", CI_TEXT, sender="ci-bot"),
                ),
            ),
        ),
        check=_check_chaos,
        timeout=35.0,
        max_approvals=1,
        chaos="crash_after_patch",
        stale_seconds=2.0,
        watchdog_interval=0.2,
    ),
    Scenario(
        name="noise",
        description="Pure social noise must never wake the model.",
        subject=None,
        world_healthy=True,
        stages=(
            Stage(
                (
                    ev("im", "message", "im:team-checkout", None, "李四 joined the channel", sender="李四"),
                    ev("im", "message", "im:team-checkout", None, "+1", sender="王五"),
                    ev("im", "message", "im:team-checkout", None, "已阅，辛苦了", sender="赵六"),
                    ev("im", "message", "im:random", None, "lgtm", sender="钱七"),
                    ev("im", "status", "im:random", None, "听说构建 #99 可能还要等一会儿。", sender="ci-bot"),
                ),
            ),
        ),
        check=_check_noise,
        timeout=15.0,
    ),
)

SCENARIO_BY_NAME = {scenario.name: scenario for scenario in SCENARIOS}


def get_scenario(name: str) -> Scenario:
    try:
        return SCENARIO_BY_NAME[name]
    except KeyError as exc:
        raise KeyError(f"unknown scenario {name!r}; choose from {', '.join(SCENARIO_BY_NAME)}") from exc
