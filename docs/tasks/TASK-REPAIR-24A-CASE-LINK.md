# TASK-REPAIR-24A — 复盘 → 案例中心联动

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（后端 + 迁移 + 页面徽标）；案例中心独立详情页未做** |
| 时间 | 2026-12-05 18:53–20:05 |
| 基线 | HEAD `f41e77c`，迁移 `144029 → 144030` |
| ADR | ADR-2026-12-05-E |

## 1. 真实关系（实测，不靠命名推断）

| 实体 | 角色 |
|---|---|
| `retrospectives` / `retrospective_findings` | **复盘权威**（正文与证据） |
| `bid_cases` / `failure_cases` | **案例展示源**（`BidKnowledgeService.search_assets` 直接读这两张） |
| `knowledge_documents` | **知识检索源**（RAG） |
| `bid_results` | 结果事实（未参与本次投影） |

原有问题：两张案例表无 `tender_id`/`biz_project_id`/`source_retrospective_id`，
案例回溯不到招标与复盘；`failure_cases` 连项目 id 都没有（只有 `project_name` 文本）。

## 2. 实施

**迁移 144030**（纯新增列 + 唯一约束，batch 模式兼容 SQLite 测试）：

| 表 | 新增 |
|---|---|
| `bid_cases` | `source_retrospective_id`、`biz_project_id`、`tender_id`；`uq_bid_cases_source_retro` |
| `failure_cases` | 同上 + `uq_failure_cases_source_retro` |

**服务**（`retrospective_service.sync_case`）：
- 触发点：`deposit`（即 CONFIRMED + 已沉淀知识），不在草稿/待审写案例
- 分流：`won → bid_cases`；`lost/invalid/abandoned → failure_cases`；`unknown` **不生成**
- 幂等：按 `source_retrospective_id` upsert，重复调用只更新
- 不复制正文：`failure_reasons` / `improvement_suggestions` / `competition_analysis`
  由对应 kind 的条目拼接，原文仍在复盘表

**API**：`GET /api/cases`（kind/project/q 过滤）、`GET /api/cases/{kind}/{id}`（回溯复盘 + 条目）

**页面**：复盘详情在沉淀成功后显示「成功/失败案例 #N」徽标；新增「投标结果」选择器
（修复了此前 UI 无法设置 中标/未中标、默认 unknown 导致永不生成案例的问题）。

## 3. 验收

**后端 6 passed**（`test_repair24a_case_link.py`）

| 用例 | 断言 |
|---|---|
| won | 生成 bid_cases，`biz_project_id/tender_id` 正确，详情回溯源复盘与 2 条条目 |
| lost | 生成 failure_cases，失败原因/改进/风险分别落到对应字段 |
| 未确认 | deposit 409，案例表 0 行 |
| 重复沉淀 | 两次 case_id 相同，库中 1 行 |
| 隔离 | 同租户他项目查不到；跨租户列表空、详情 404 |
| unknown | 不生成任何案例 |

**Chromium 4/4**：新建复盘 → 设 lost → 加条目 → 提交 → 确认 → 沉淀 → 显示「失败案例 #2」

**数据库**：
```
failure_cases: (1, retro 1, project 20, tender 11), (2, retro 5, project 14, tender 6)
bid_cases:     (2, retro 3, project 20, tender 12)   ← 旧行 source 为 NULL，不受影响
```

**迁移**：独立库 `bid_mig_test` up → down（列归零）→ up 全通过；开发库升至 **144030**。

## 4. 遗留

- 案例中心页面（`BidKnowledgeCenter`）未加"来源复盘"列；`/api/cases` 已是现成数据源
- `failure_cases` 展示名仍由服务拼成 `FailureCase-{id}`，未用 `project_name`（既有行为，未改）
- 证据（`evidence_kind/id`）存在复盘条目里，案例详情已透出，但未做证据跳转链接
