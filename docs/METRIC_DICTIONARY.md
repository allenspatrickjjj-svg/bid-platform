# 统一指标字典（REPAIR-25）

> 原则：**只写能从真实数据算出的口径**。算不出的指标写 `null` + 原因，不编造公式。
> 三台：首页总指挥台 `/api/home`、作战指挥台 `/api/workbench/projects/{id}`、项目驾驶舱 `/api/projects/{id}/dashboard`。

## 1. 已完成统一

| 指标 | 公式 | 数据源 | 范围 | 更新 |
|---|---|---|---|---|
| 在办项目 `active_count` | `count(biz_projects where status=active)` | `biz_projects` | 租户 | 请求时 |
| 7 天内截止 `due_7d` | `count(tenders where bid_deadline ∈ [today, today+7])` | `tenders` | 租户 | 请求时 |
| **未完成任务 `tasks_open`** | `count(wb_tasks where status!=done)` | `wb_tasks` | 租户 + active 项目 | 请求时 |
| 招标总数 `month_bids` | `count(tenders)`（**注意：不是本月新增**，字段名历史遗留） | `tenders` | 租户 | 请求时 |
| 完成度 `completion` | `done/total * 100`（无任务 → null） | `wb_tasks` | 项目 | 请求时 |
| 预计得分 `expected_score` | `sum(score_items_v2.target_score)`（无卡/无目标分 → null） | `score_cards` + v2 | 项目 | 请求时 |

## 2. 未统一（缺业务定义，不擅自编造）

| 指标 | 现状 | 卡点 | 建议 |
|---|---|---|---|
| 风险等级 `risk_level` | 首页恒 0；驾驶舱 null；复盘有 risk 条目 | 无风险等级模型（等级/阈值/来源未定义） | 先定等级枚举与判定源（复盘条目？逾期？报价偏离？） |
| 统计时间窗 `time_window` | 三台均 `all_time` | 接口无时间参数；历史数据缺可靠发生时间 | 先补 `created_at` 可用性，再加 `from/to` 参数 |
| 预计得分（指挥台侧） | 指挥台给 技术60/商务15/价格25（权重） | 权重 ≠ 得分；两处语义不同 | 明确"权重"与"目标分"是两种指标，分别命名 |

## 3. 返回契约

`GET /api/home` → `kpis` + `metrics_meta`（逐指标 source/scope/note）
`GET /api/projects/{id}/dashboard` → `metrics{completion,expected_score,risk_level,time_window}`
每项形如 `{value, formula, source, scope, null_reason}`；`value=null` 表示"无法计算"，前端显示 `—` 而非 0。

## 4. 项目过滤规则

- 首页：租户级，无项目参数
- 指挥台 / 驾驶舱：路径参数 `project_id`，服务端按 `biz_project_id` 过滤，跨租户 404


## 5. REPAIR-30 复核（2026-12-05）

| 指标 | 首页 | 指挥台 | 驾驶舱 | 结论 |
|---|---|---|---|---|
| 任务统计 | `tasks_open`（wb_tasks） | tasks 列表 | tasks | 已同源 |
| 完成度 | — | — | `completion` | 单点定义 |
| 预计得分 | — | 权重 60/15/25（**不同语义**） | `expected_score` | 语义不同，已分别命名 |
| 风险等级 | 0（占位） | — | `null` + `risk_signals` | 未建模 |
