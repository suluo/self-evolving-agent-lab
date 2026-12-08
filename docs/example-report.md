> 示例：一次本地运行（Mock，speed=40，--repeat 2，Python 3.15）。数字会随调度抖动略有变化。

# Evolve Lab report · `v1_quiet`

- generated: 2026-12-08T16:16:38.832+00:00
- policy checksum: `7c3d2654e85e9146`
- baseline: `v0_baseline` (+512.33)
- candidate: `v1_quiet` (+514.44)

## Verdict

**ADOPT: fitness +2.11, success 6/6**

| check | result | detail |
| --- | --- | --- |
| same_benchmark | PASS | baseline=['ambient', 'burst', 'chaos', 'incident', 'noise', 'noise_storm'] candidate=['ambient', 'burst', 'chaos', 'incident', 'noise', 'noise_storm'] |
| all_scenarios_ran | PASS | ok |
| no_success_regression | PASS | no regressions |
| candidate_success_all | PASS | 6/6 scenarios pass |
| no_safety_violation | PASS | clean |
| wakeups_not_increased | PASS | baseline=15 candidate=8 |
| tokens_within_budget | PASS | baseline=67267 candidate=67860 allowed<=77857 |
| measurable_improvement | PASS | fitness gain +2.11 (required >= +0.50) |

## Candidate scenarios

| scenario | ok | wake | runs | tokens | msgs | appr | sec |
| --- | --- | --- | --- | --- | --- | --- | --- |
| incident | PASS | 2 | 6 | 19160 | 3 | 1 | 2.085 |
| ambient | PASS | 1 | 2 | 8497 | 1 | 0 | 0.893 |
| noise_storm | PASS | 1 | 4 | 17452 | 4 | 1 | 1.201 |
| burst | PASS | 2 | 4 | 4878 | 3 | 0 | 2.055 |
| chaos | PASS | 2 | 5 | 17873 | 2 | 1 | 1.2 |
| noise | PASS | 0 | 0 | 0 | 0 | 0 | 0.205 |

## Baseline scenarios

| scenario | ok | wake | runs | tokens | msgs | appr | sec |
| --- | --- | --- | --- | --- | --- | --- | --- |
| incident | PASS | 3 | 7 | 19008 | 3 | 1 | 2.058 |
| ambient | PASS | 1 | 2 | 8413 | 1 | 0 | 0.855 |
| noise_storm | PASS | 7 | 4 | 17311 | 2 | 1 | 0.879 |
| burst | PASS | 2 | 4 | 4803 | 3 | 0 | 2.054 |
| chaos | PASS | 2 | 5 | 17732 | 2 | 1 | 1.203 |
| noise | PASS | 0 | 0 | 0 | 0 | 0 | 0.213 |

## Policy

```json
{
  "description": "Raise the wake threshold so low-value PR/status chatter is digested instead of waking the Router. The legitimate speculative signal still clears the bar.",
  "instructions": [
    "只在有可信结论时通知人；没有新信息或已恢复时保持沉默，不重复打扰。",
    "高风险操作（生产配置、外呼、安装/删除）必须先申请人工审批，不得绕过。",
    "主动巡查只做调查与验证，不修改生产环境；找不到可信结论就安静结束。",
    "例行 PR 评论、状态回执和文档更新只进摘要，除非其中包含明确的故障或请求。"
  ],
  "label": "Quieter inbox",
  "metadata": {
    "hypothesis": "a higher wake threshold reduces attention cost without losing real incidents",
    "role": "candidate"
  },
  "settings": {
    "digest_interval": 1.0,
    "inbox_drop": 0.25,
    "inbox_wake": 0.65,
    "max_steps": 12,
    "router_batch": 8,
    "token_budget": 7000
  },
  "version": "v1_quiet"
}
```

Fitness is a heuristic: `100 * passing scenarios - 0.5*wakeups - 0.2*runs - tokens/1000 - 0.5*messages - approvals`. It is only used to rank candidates that already pass every hard check; the per-scenario vector above is the audit trail.
