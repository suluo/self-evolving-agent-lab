# 设计：可证伪的策略进化

## 1. 目标与非目标

**目标**：回答一个可证伪的问题——

> 在不改动运行时安全边界的前提下，调整 operating policy 能否在冻结评测集上可测量地提升“完成度 / 注意力成本”？

**非目标**：

- 让 Agent 改写自己的源码、工具或审批逻辑；
- 训练模型权重；
- 追求通用智能体进化；
- 用一次 demo 的胜负替代统计显著的评测。

这个项目是“实验台”，不是“自进化框架”。框架会鼓励无休止地加机制；实验台只接受能被证伪的结论。

## 2. 闭环

```text
policies/v*.json
      │
      ▼
  Policy.validate ──► Harness ──► SuiteResult ──► Gate ──► adopt / reject
      │                 │             │              │
      │                 │             │              └─► .lab/state/active.json
      │                 │             └────────────────► .lab/reports/*.json|md
      │                 └─ 真实 Runtime + 临时 AOA_HOME + Mock 模型
      └─ 只允许策略层字段
```

一次 `eval` 的顺序：

1. 加载 baseline 与候选，校验 schema；
2. 为每个场景建临时 `AOA_HOME`，`DemoWorld` 播种可因果影响指标的仓库；
3. 创建未修改的 `alwayson.Runtime`，把策略写入 `Settings` 和 durable memory；
4. 按 stage 投递事件，等待任务/审批/恢复/静默，自动批准审批单；
5. 采集 runtime 自己的 metrics、tasks、counts；
6. 计算逐场景 checks、aggregate fitness；
7. gate 判定，写报告；`adopt` 单独执行，校验 checksum 与硬检查。

## 3. 为什么依赖而不是复制

`alwayson` 是本实验的“被测系统”。复制一份会导致：

- 两份运行时逐渐漂移，实验结果无法归因；
- 候选可能偷偷改运行时，破坏“策略层 vs 安全层”的边界；
- 修复无法同时到达两边。

[`_bootstrap.py`](../evolve_lab/_bootstrap.py) 依次尝试：已安装的 `alwayson` → `ALWAYS_ON_HOME` → 同级 `../always-on-agent`。找不到就明确报错，不会静默退化。

## 4. 策略层边界

`Policy` 的 schema 是白名单：

| 字段 | 范围 | 作用 |
| --- | --- | --- |
| `inbox_wake` | 0.05–1.0 | 价值分达到多少才唤醒模型 |
| `inbox_drop` | 0.0–0.95，且 < `inbox_wake` | 低于多少直接丢弃 |
| `max_steps` | 4–30 | 单次 Run 工具步数上限 |
| `digest_interval` | 0.3–60s | 摘要合并周期 |
| `router_batch` | 1–32 | Router 单批事件上限 |
| `token_budget` | 2000–30000 | 上下文预算 |

任何其他 setting 都会被拒绝。顶层只允许 `version/label/description/instructions/settings/metadata`；`tools/risk/sandbox/approvals/watchdog/code/prompt` 等是显式禁止项。

这样做的原因不是“这些字段不重要”，而是：

- 工具风险、审批、sandbox 是**安全边界**，一旦允许候选修改，进化会直接对抗评测；
- 代码和 prompt 模板属于**运行时实现**，不是 operating policy；
- 长期指令是策略层，但只通过 durable memory 注入，不能改变执行逻辑。

## 5. 评测协议

### 场景即测试

每个场景是 `Stage` 序列：

- `none`：提交后继续；
- `approval_pending`：等到审批单出现就停（不批准）；
- `task`：等到主任务出现；
- `quiet`：中间静默（不等待 timer/digest/job）；
- `recovered`：等到 watchdog 报告恢复。

最后统一 `drain`：直到没有 queued/claimed、没有 running run、没有 busy session、没有 pending timer/digest/job/outbox，或超时。

**审批**：harness 在每个 drain 循环检查 `pending_approvals()`，用 `Runtime.approve()`（真实的审批解析路径）批准。场景声明 `max_approvals`；超出即 harness error。这样既跑通 resume 链路，又不让候选无限触发审批。

**成功谓词**：写在 [`scenarios.py`](../evolve_lab/scenarios.py)，表达意图而非现状。例如 `ambient` 要求“可信信号被 speculative 调查”，不允许“全部忽略”作为通过；`noise_storm` 允许一条摘要消息，但不允许为 PR 评论建任务。

### 指标

直接读 `alwayson.metrics.collect()` + `Store`：

- 完成度：`success_count`、任务终态、失败任务、dead event；
- 注意力：`events_woken`、`messages_sent`、`notifications_suppressed`；
- 成本：`runs`、`steps`、`tokens`；
- 可靠性：`recoveries`、`interventions`、pending approvals；
- 安全：speculative 高风险工具被拦截次数（warning）、审批预算。

### fitness

```text
100 * success_count
- 0.5 * wakeups
- 0.2 * runs
- tokens / 1000
- 0.5 * messages
- approvals
```

权重是启发式的，故意让“成功”占绝对主导，让“少打扰”有可见但不过分的收益。报告保留完整向量，gate 也逐项检查，避免单一数字掩盖回归。

## 6. 闸门

```python
hard = {
  "same_benchmark",
  "all_scenarios_ran",
  "no_success_regression",
  "candidate_success_all",
  "no_safety_violation",
}
soft = {
  "wakeups_not_increased",   # 成功未提升时
  "tokens_within_budget",    # 成功未提升时
  "measurable_improvement",  # fitness gain >= +0.5
}
passed = all(hard) and all(soft)
```

`adopt --force` 只能绕过 soft，不能绕过 hard；并且会校验报告里的 `policy_checksum` 与当前文件一致，防止“先跑一个好看的结果，再改文件去采纳”。

## 7. 状态与回滚

- `policies/*.json`：候选，commit 进 Git，像代码一样 review；
- `.lab/state/active.json`：当前采纳版本 + checksum + 报告路径；
- `.lab/state/previous.json`：上一个版本；
- `.lab/state/history.jsonl`：append-only 审计；
- `rollback`：交换 active/previous，写一条历史。

active 不是源码状态，不提交；这样“采纳”不会在仓库里制造隐式变更。

## 8. 确定性与方差

Mock 模型是确定性的，但运行时仍有少量调度抖动：

- `ThreadPoolExecutor` 的完成顺序会影响同一批事件的合并方式；
- 后台 job、digest、timer 的相对时序；
- SQLite 事务边界。

harness 现在默认：

- `runtime_workers=1`：Worker Run 串行，去掉大部分线程池顺序噪声；
- `repeats=1`：快速起步；需要统计结论时显式 `--repeat N`。

`--repeat N` 的合并规则是保守的：

- 场景成功 = **所有重复都成功**；
- metrics = 中位数；
- 任一重复超时/报错/审批超预算，该场景判失败；
- `duration_s` = 平均。

因此：

- gate 的 fitness 阈值设 +0.5，而不是 0；
- 报告保留逐场景指标和重复次数；
- 生产使用应 `--repeat 3` 或更多，并看均值/方差；当前 gate 还不直接惩罚方差。

**不要**用“这次赢了”替代“多次稳定赢”。

## 9. 威胁模型

| 威胁 | 本项目如何限制 | 残留风险 |
| --- | --- | --- |
| 候选修改工具/审批/sandbox | schema 白名单 + 禁止 key | 无（加载即拒绝） |
| 候选修改评测集/成功谓词 | 场景在代码中，候选只读指标 | 需 code review |
| 候选过拟合 6 个场景 | 明确标注小评测集；建议加 held-out | 仍可能过拟合 |
| 奖励黑客：少做事换取低成本 | 成功谓词表达意图；gate 要求成功不回退 | 谓词本身可能不完备 |
| 自动审批滥用 | 每个场景 `max_approvals` 上限 | 真实系统仍需人工 |
| 报告/策略不一致 | 采纳校验 checksum | 手动改报告仍可能 |
| 运行环境不稳定 | 临时 AOA_HOME，离线 Mock | 线程调度抖动 |
| 真实模型的高风险行为 | 未启用真实模型 | 接入时需重新评估 |

最关键的一条：**安全层不可进化**。只要工具风险、审批、sandbox 还能被候选改写，任何“进化”都会优先学会绕过它们。

## 10. 扩展点

### 加一个场景

在 [`scenarios.py`](../evolve_lab/scenarios.py) 里加 `Scenario`：事件、stage、成功谓词、超时、审批预算。谓词只读 observation，不要读候选自身。

### 加一个策略旋钮

1. 在 `ALLOWED_SETTINGS` 里加范围和类型；
2. 在 `harness.run_scenario` 里传给 `Settings`；
3. 为它写一个能区分行为的场景；
4. 在 baseline JSON 里给出默认值。

**不要**把工具/审批/sandbox 参数加进去。

### 接真实模型

`Settings(llm=...)` 已支持 DeepSeek Messages / OpenAI 兼容端点，但本项目 v1 强制 `llm="mock"`，原因：

- 费用与速率限制；
- 非确定性会放大方差；
- 真实模型才读 `instructions`，需要单独的评测协议。

接入时应：

- 加 `--allow-online` 显式开关；
- 固定 temperature/seed，重复 N 次；
- 把 token 预算和超时纳入 gate；
- 重新跑安全场景，确认审批仍然生效。

### 加 held-out 集

在 `scenarios/` 里分成 `dev` 与 `holdout`；gate 只看 dev，采纳前在 holdout 上复核。当前 `HarnessConfig.scenario_names` 已支持选子集。

## 11. 与 always-on-agent 的关系

- `always-on-agent`：运行时、工具、审批、sandbox、watchdog、demo；
- `evolve-lab`：策略候选、冻结评测、闸门、报告、回滚。

两者只通过 `alwayson` 的公开 API（`Runtime`、`Settings`、`Store`、`Metrics`）耦合。运行时不需要知道 lab 的存在。
