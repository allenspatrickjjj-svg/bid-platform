# TASK-REPAIR-25 — 三台指标统一（首页 / 指挥台 / 驾驶舱）

| 项 | 内容 |
|---|---|
| 状态 | **PARTIAL**（已统一「任务」口径并加口径元数据；其余指标需产品定义） |
| 时间 | 2026-12-05 16:20–16:55 |

## 1. 实测口径对比（project 12 / tenant 1）

| 面 | 接口 | 关键数字 | 与数据库核对 |
|---|---|---|---|
| 首页总指挥台 | `GET /api/home` | active_count=7, month_bids=9, tasks_open=0, win_rate=0 | 7 / 9 ✅ |
| 作战指挥台 | `GET /api/workbench/projects/12` | totals 技术60/商务15/价格25（分值权重） | 来自评分卡权重 |
| 项目驾驶舱 | `GET /api/projects/12/dashboard` | scores=18, tasks=0, products=0 | 18 ✅（V2） |

三台**不是同一组指标**：首页看"数量"，指挥台看"分值权重"，驾驶舱看"项目明细"。
真正的分裂点是 **任务数**：

```python
# 修改前 routers/home.py
"tasks_open": 0,   # 注释称"canonical 无任务权威"——但 wb_tasks 早已存在
```

## 2. 修复（口径统一，非新增功能）

- `tasks_open` 改为统计 `wb_tasks(status != 'done')`（canonical 项目维度，限当前租户的 active 项目）
- 新增 `metrics_meta`，逐指标声明 `source` / `scope` / `note`，前端可直接展示口径
- `month_bids` 保留字段名以兼容前端，但元数据显式标注"租户内招标总数，不是本月新增"

## 3. 验收

| # | 断言 | 结果 |
|---|---|---|
| 01 | 首页 `tasks_open` 读取工作台任务 | 无任务=0 |
| 02 | 插入 1 条 `wb_tasks` 后 | **tasks_open=1**（旧代码恒为 0） |
| 03 | `metrics_meta` 返回 | active_count/due_7d/tasks_open… |
| 04 | 首页浏览器渲染、无 JS 异常 | 3/3 |

## 4. 未统一（需产品定义）

| 指标 | 分歧 |
|---|---|
| 「完成度」 | 首页无该指标；工作台 summary `exists:false`；旧项目表有 completion 字段 |
| 「预计得分」 | 指挥台给分值权重；驾驶舱给评分项；无统一"预计总分" |
| 「风险」 | 首页 risk_count 恒 0；复盘 risk 条目 ≠ 项目风险等级 |
| 时间范围 | 首页无时间窗参数；驾驶舱/指挥台无时间维度 |

这些不是口径 bug，而是**缺少指标定义**。需要产品给出：每个指标的名称、公式、时间窗、维度，
再决定是否建统一聚合层（`/api/metrics`）。
