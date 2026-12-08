# evolve-lab

> 一个**可证伪的 Agent 策略进化实验台**：在真实的 always-on runtime 上，只改变允许变化的策略层，用冻结的评测集打分，通过闸门后才允许采纳，并保留一键回滚。

这不是“会改自己代码的 Agent”。它刻意把可进化面收窄到**运行策略**（inbox 阈值、步数预算、批处理、摘要节奏、长期指令），把工具、审批、沙箱、代码、风险表留在**不可进化层**。先有评测和闸门，再谈进化。

配套运行时：[`always-on-agent`](../always-on-agent)（MIT，Python 标准库 + SQLite）。

---

## 它现在能做什么

- 用真实的 `alwayson.Runtime` 跑 6 个冻结场景：事故、主动巡查、噪音洪峰、事件洪峰、崩溃恢复、纯噪音；
- 对每个候选策略产出**逐场景指标**（成功、唤醒数、Run 数、tokens、消息、审批、恢复、耗时）；
- 用 gate 判断“是否真的更好”：成功不能回退、安全不能破、注意力不能变贵、fitness 必须提升；
- 采纳后写入 `active.json`，保留 `previous.json`，`rollback` 一键回退；
- `evolve` 在允许的参数空间内做有界随机搜索，可复现（固定 seed）；
- 全部默认离线：Mock 模型、临时 SQLite、无网络、无外部凭据。

**它不能做什么**：改自己的源码、改工具风险等级、删审批、放松 sandbox、改评测集、训练模型。

---

## 30 秒体验

要求 Python **3.11+**。本项目默认从同级目录加载 `alwayson`，也可以先 `pip install -e ../always-on-agent`。

```bash
cd self-evolving-agent-lab
export PYTHONPATH=../always-on-agent:$PYTHONPATH   # 或用 pip install -e ../always-on-agent

python3.11 -m evolve_lab doctor --smoke
python3.11 -m evolve_lab list
python3.11 -m evolve_lab eval --policy v1_quiet
```

本机（macOS）默认 `python3` 是 3.9，请显式用 `python3.15` / `python3.11`。

`eval` 会各跑一遍 baseline 和候选，写出 JSON + Markdown 报告：

```text
baseline: v0_baseline
  success 6/6 · fitness +511.49 · runs 22 · wakeups 15 · tokens 68108 · 7.3s
candidate: v1_quiet
  success 6/6 · fitness +514.11 · runs 21 · wakeups 8 · tokens 68687 · 7.7s

gate: ADOPT: fitness +2.62, success 6/6
  PASS  no_success_regression    no regressions
  PASS  no_safety_violation      clean
  PASS  wakeups_not_increased    baseline=15 candidate=8
  PASS  tokens_within_budget     baseline=68108 candidate=68687 allowed<=78824
  PASS  measurable_improvement   fitness gain +2.62 (required >= +0.50)
```

采纳、回滚：

```bash
python3.11 -m evolve_lab adopt --candidate v1_quiet
python3.11 -m evolve_lab status
python3.11 -m evolve_lab rollback
```

有界搜索：

```bash
python3.11 -m evolve_lab evolve --iterations 4 --seed 7
python3.11 -m evolve_lab evolve --iterations 8 --seed 7 --save   # 胜者写入 policies/
```

`eval-all` 会跑所有候选并打印排行榜；两个负对照（`v2_eager` 行为回退、`v3_instructions_only` 无提升）预期被拒。

---

## 为什么单独建项目

1. **风险不同**：自修改/自采纳需要评测、闸门、回滚、审计；教学运行时不该承担这些。
2. **生命周期不同**：评测集要长期冻结和版本化；运行时应该稳定。
3. **失败模式不同**：运行时挂了是 bug；进化机制挂了可能是“悄悄变差”，需要独立的回归门禁。
4. **保持诚实**：`always-on-agent` 的文档明确写了 Dreaming 未实现、Watchdog 是确定性阈值。把进化硬塞进去，要么文档失真，要么边界变糊。

本项目**依赖**运行时而不是 fork/copy：运行时只有一份，不会漂移。

---

## 可进化层 vs 不可进化层

| 层 | 内容 | 本项目 |
| --- | --- | --- |
| 策略层（可进化） | `inbox_wake`、`inbox_drop`、`max_steps`、`digest_interval`、`router_batch`、`token_budget`、长期指令 | 候选 JSON 只能改这些 |
| 执行/安全层（不可进化） | 工具白名单、工具风险等级、审批流程、sandbox、watchdog、代码、评测集 | 加载时直接拒绝相关 key |

`Policy` 的 schema 校验会拒绝 `tools`、`risk`、`sandbox`、`approvals`、`watchdog`、`code`、`prompt` 等顶层字段，以及任何未知参数。见 [`policy.py`](evolve_lab/policy.py)。

> 注意：策略层里的 `instructions` 会写入 durable memory，真实模型会读；但在确定性 Mock 下它是**惰性的**，只有数值旋钮会改变行为。`v3_instructions_only` 就是用来演示这一点的负对照。

---

## 评测协议

6 个场景，全部离线、确定性优先：

| 场景 | 故事 | 关键成功条件 |
| --- | --- | --- |
| `incident` | 告警 → 修复 → 审批 → 复查 | 任务终态、审批已解决、有报告、无 dead event |
| `ambient` | 未被点名但可信的信号 | 创建 **speculative** 任务并安静结束；闲话不建任务 |
| `noise_storm` | 1 个真告警 + 6 条 PR 评论 | 告警处理；不为 PR 建任务；非摘要消息 ≤ 2 |
| `burst` | 8 个事件同时到达 | 规则过滤 ≥2、摘要合并 ≥2、异步任务完成 |
| `chaos` | Worker 改完代码后崩溃 | Watchdog 恢复 ≥1、任务最终完成 |
| `noise` | 纯社交噪音 | 0 任务、0 唤醒、0 消息 |

每个场景由若干 `Stage` 组成：提交一组事件 → 等待任务/审批/恢复/静默。审批由 harness 自动批准（`by="evolve-lab"`），数量有上限；超出上限直接判失败。成功条件是**意图**，不是“当前策略碰巧做到的事”，所以“什么都不做”不会赢。

指标来自运行时自己的 `metrics` / `tasks` / `outbox`，不额外埋点、不改运行时。

### fitness

```text
fitness = 100 * 通过场景数
        - 0.5 * 唤醒次数
        - 0.2 * Run 次数
        - tokens / 1000
        - 0.5 * 发消息数
        - approvals
```

fitness 只用于**在已经通过硬检查的候选之间排序**，不是唯一真理。报告保留完整逐场景向量，方便人审。

### gate

采纳必须同时满足：

1. 和 baseline 跑的是同一套场景；
2. 候选全部场景成功；
3. 没有成功回退；
4. 没有 harness/安全违规；
5. 成功没有提升时，唤醒数不能增加、tokens 不能超基线 15%；
6. fitness 增益 ≥ +0.5。

硬检查（成功回退、安全问题）即使 `--force` 也不能绕过。

---

## 命令

| 命令 | 作用 |
| --- | --- |
| `doctor [--smoke]` | 检查 Python/运行时/策略，可选跑 noise 冒烟 |
| `list` | 列出策略、参数、指令数、当前 active |
| `eval --policy X` | baseline vs X，写报告，打印 gate |
| `eval-all` | 所有策略 vs baseline，排行榜 |
| `adopt --candidate X` | 读取最近报告并采纳；校验 checksum 与硬检查 |
| `rollback` | 回到上一个 active |
| `evolve --iterations N --seed S` | 有界随机搜索；`--save` 写回 `policies/`，`--adopt` 直接采纳 |
| `status` | active / previous / 历史 / 最近报告 |

退出码：`0` 正常；`1` 没有可采纳的候选或拒绝；`2` 策略 schema 错误；`130` 中断。

---

## 目录

```text
self-evolving-agent-lab/
├── evolve_lab/
│   ├── policy.py       # 策略 schema；可进化边界
│   ├── scenarios.py    # 冻结场景 + 成功谓词
│   ├── harness.py      # 临时 AOA_HOME、事件编排、自动审批、指标采集
│   ├── gate.py         # 采纳闸门
│   ├── report.py       # JSON + Markdown 报告
│   ├── state.py        # active/previous/回滚/历史
│   ├── cli.py          # init/list/eval/adopt/rollback/evolve/status/doctor
│   └── _bootstrap.py   # 定位 alwayson（依赖而非复制）
├── policies/           # 版本化候选（committed）
│   ├── v0_baseline.json
│   ├── v1_quiet.json
│   ├── v2_eager.json            # 负对照
│   └── v3_instructions_only.json # 负对照
├── tests/              # 36 个离线测试
├── docs/design.md      # 设计、威胁模型、扩展点
├── docs/benchmark.md   # 场景与判定细节
└── .lab/               # 生成物（gitignored）：reports/state/candidates/tmp
```

---

## 结果（一次本地运行，Mock）

| 策略 | 成功 | 唤醒 | Run | tokens | fitness | 结论 |
| --- | --- | --- | --- | --- | --- | --- |
| `v0_baseline` | 6/6 | 15 | 22 | 68,108 | +511.49 | 基线 |
| `v1_quiet` | 6/6 | **8** | 21 | 68,687 | **+514.11** | 采纳 |
| `v2_eager` | 4/6 | 18 | 23 | 68,785 | +308.12 | 拒绝：成功回退 + 唤醒变多 |
| `v3_instructions_only` | 6/6 | 15 | 22 | 68,825 | +510.77 | 拒绝：Mock 下指令惰性，无可测提升 |

`v1_quiet` 把 7 次低价值唤醒换成摘要，成功率不变；fitness 只提升 2.62，属于“小而真实”的改进，不是碾压。这个尺度是有意的：**闸门不接受“看起来更忙”的策略。**

运行间存在少量调度抖动（线程池顺序、批处理合并），tokens 可能有 ±0.5% 波动；fitness 阈值 +0.5 就是为此留的余量。生产使用应重复 N 次取均值，见 [`docs/design.md`](docs/design.md#确定性与方差)。

---

## 安全边界与已知限制

- **不是自修改代码**：`apply_patch`/`write_file` 只能改任务的 `.alwayson/workspace`，改不到本项目或运行时源码。
- **只评测策略层**：工具、审批、sandbox、watchdog 不在候选 JSON 里，schema 会拒绝。
- **评测集不可被候选改写**：场景和成功谓词在代码里，候选只能读指标。
- **审批是模拟的**：harness 自动批准高风险操作；真实系统应保留人工审批。
- **Mock 下指令惰性**：`instructions` 只对真实模型有行为影响；数值旋钮才可测。
- **小评测集**：6 个场景能防“明显变差”，不能证明泛化；过拟合风险真实存在。
- **单机、离线、无并发多副本**：临时 SQLite，一次一个 suite。
- **没有真实 LLM 路径**：为避免费用与不确定性，v1 强制 `llm="mock"`；接真实模型是明确的扩展点，不是默认行为。

---

## 测试

```bash
python3.11 -m unittest discover -s tests -v
```

36 个测试：策略 schema/越界/禁止层、闸门的通过/回退/安全/无提升/唤醒增加、报告与状态回滚、CLI、场景定义，以及两个真实 harness 场景（noise、ambient）。

---

## 参考

- 运行时：[`always-on-agent`](../always-on-agent)
- 设计：[`docs/design.md`](docs/design.md)
- 场景与判定：[`docs/benchmark.md`](docs/benchmark.md)
- 示例报告：[`docs/example-report.md`](docs/example-report.md)

## License

MIT
