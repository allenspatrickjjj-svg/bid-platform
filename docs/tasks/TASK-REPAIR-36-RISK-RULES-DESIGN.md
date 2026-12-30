# REPAIR-36 — 风险等级业务规则设计（DESIGN_ONLY / NEEDS_APPROVAL）

| 项 | 内容 |
|---|---|
| 状态 | DESIGN COMPLETE（规则未定义，**禁止实施**） |
| 关联 | ADR-2026-12-05-G（PROPOSED）、`docs/RISK_SIGNALS.md` |

## 输入（真实信号）
9 项 `risk_signals` 已在驾驶舱暴露；其中 6 项可算、`deadline_coverage` 只算覆盖率
（列是 varchar）、`document_completeness` 与 `quote_anomaly` 为 null+原因。

## 规则模型（待批）
```
risk_rule_sets(id, version, status, created_by, confirmed_by, created_at)
risk_rule_items(rule_set_id, signal_key, operator, threshold, weight, enabled)
risk_evaluations(id, project_id, rule_set_version, signals_json, result, evaluated_at)
```
- 规则以数据形式版本化，不硬编码阈值；
- 每次计算留信号快照与规则版本，结果可复算；
- 未配置规则 → `risk_level=null` + `null_reason`，不回退默认阈值；
- 规则变更走人工确认与审计，禁止 AI 自动调阈值。

## 仍需产品定义
1. 等级枚举（如 LOW/MEDIUM/HIGH）
2. 每信号的阈值与合成规则（加权 or 取最严）
3. 统计时间窗

缺任一项即保持 null，不实施。
