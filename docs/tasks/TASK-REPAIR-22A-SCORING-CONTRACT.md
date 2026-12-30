# REPAIR-22A — 评分体系数据源统一：契约与迁移方案

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（调查 + 服务端适配已实施；无迁移、无双写）** |
| 时间 | 2026-12-05 14:50–15:30 |
| 关联 ADR | ADR-2026-12-05-B |

## 1. 真实表结构（information_schema 实测）

| 表 | 行数 | 关键列 | 写入方 |
|---|---|---|---|
| `score_cards` | **19** | id, tenant_id, **tender_id**, name, total_score, status | `POST /api/tenants/{t}/score-cards` |
| `score_items_v2` | **68** | id, tenant_id, **score_card_id**, requirement_id, category, name, weight, max_score, target_score, current_score, status | `POST /api/score-cards/{id}/items`、`PATCH /api/score-items/{id}` |
| `score_items`（legacy） | **0** | id, **project_id**, category, name, requirement, max_score, target_score, current_score, strategy, status | **无任何写入点**（全仓仅测试引用） |

结论：legacy 是**死模型**，不是"另一套并行体系"。

## 2. 读写链路

```
V2:  tender ──▶ score_cards ──▶ score_items_v2
      ▲                              ▲
      │                              └── PATCH /api/score-items/{id}（评分标准工作台）
      └── 技术分析 analysis_items.score_item_ids（/api/analysis-items/{id}/score-links）

legacy: project ──▶ score_items（无生产者，恒空）
```

前端取数：

| 页面 | 端点 | 体系 |
|---|---|---|
| 评分标准工作台 `ScoringWorkbench` | `/api/projects/{id}/score-cards`、`/api/score-cards/{id}/items` | V2 |
| 项目驾驶舱 `scores` | 原 `/api/projects/{id}/dashboard` 内联 ScoreItem | **legacy → 已改为 V2** |
| 技术分析 score-links | `/api/analysis-items/{id}/score-links` | 引用 V2 item id |
| 报价 | 不直接引用评分（经 tender 关联） | — |

## 3. 统一数据契约

```ts
// 权威来源：score_cards + score_items_v2
type ScoreItemContract = {
  id: number
  project_id: number          // 由 tender.biz_project_id 推导
  tender_id: number
  score_card_id: number
  score_card_name: string
  category: string            // technical | commercial | price
  name: string
  requirement: null           // V2 用 requirement_id 关联，未内联文本 → 显式 null
  max_score: number
  target_score: number
  current_score: number
  weight: number
  strategy: null              // V2 无该字段
  status: string
  version: 0
  source: 'score_cards_v2'
}
```

`GET /api/projects/{id}/dashboard` 新增顶层 `scores_source`：
`score_cards_v2` | `score_items_legacy`（仅 V2 无数据时回退）| `empty`。

## 4. 已实施

`routers/projects.py`：
- 先按 `biz_project_id → tenders → score_cards → score_items_v2` 聚合
- V2 为空时才回退 legacy，并在 `scores_source` 标明
- 不新建表、不双写、不改 score_cards 结构

**验收**：`/api/projects/12/dashboard` → `scores=18, source=score_cards_v2`（此前 0）；
项目 20 → 0 且不串项目 12 数据；Chromium 4/4。

## 5. 兼容与迁移方案（未执行，需审批）

| 阶段 | 动作 | 风险 |
|---|---|---|
| P0（已完成） | 服务端读时适配，旧响应形状不变 | 低 |
| P1 | 前端驾驶舱改用 V2 字段（tender_id / score_card_id），去掉对 `requirement/strategy` 的依赖 | 低 |
| P2 | 若确认无需保留 legacy：**先双跑观测**（只读对比），再删除 `score_items` 表 | 高，需审批 |
| P3 | `requirement` 文本改为 JOIN `requirements` 表填充，替代 null | 中 |

**明确不做**：v2→legacy 双写（ADR-B 禁止）。

## 6. 遗留

- `requirement` 目前为 `null`（V2 用 `requirement_id`），驾驶舱如需展示需 JOIN
- `strategy` 在 V2 无对应字段，旧页面若依赖需产品确认来源
