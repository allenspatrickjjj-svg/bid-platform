# TASK-REPAIR-17 — 报价版本绑定技术分析版本

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE** |
| 时间 | 2026-12-05 10:40–11:15 |
| 前置 | REPAIR-14 遗留：`bind-analysis` 从未被调用，报价与分析无正式关联 |

## 1. 后端既有约束（未改，直接复用）

`POST /api/pricing/quote-versions/{id}/bind-analysis`（`quote_service.bind_analysis`）：
- 仅接受 **CONFIRMED** 分析版本（草稿一律拒绝，`DRAFT_ANALYSIS_AS_FORMAL_PRICE_INPUT=0`）
- 分析所属 tender 必须等于报价所属 tender
- 租户守卫 + `quote.write` 权限
- 写入 `source_analysis_version_id` / `source_analysis_status_snapshot`

## 2. 前端新增

`PricingCenter.tsx` 版本明细增加「定价输入（分析版本）」区块：
- 列出该招标的 **CONFIRMED** 分析版本，绑定按钮调用既有 API
- 已绑定时展示 `已绑定分析版本 #N（CONFIRMED）`
- 无 CONFIRMED 时明确提示"草稿不得作为正式定价输入"，不放假按钮

## 3. 验收

**后端 4 passed**（`test_repair17_quote_bind_analysis.py`）

| 用例 | 断言 |
|---|---|
| 绑定 CONFIRMED | 200 且 `source_analysis_version_id` 落库、快照=CONFIRMED、重读一致 |
| 绑定 DRAFT | 400/409 且提示 CONFIRMED |
| 跨招标 | 拒绝，且报价的 `source_analysis_version_id` 仍为 NULL |
| 跨租户 | 拒绝 |

**Chromium 5/5**

| # | 断言 | 结果 |
|---|---|---|
| 01 | 选中招标 10 | PASS |
| 02 | 出现绑定入口 | PASS |
| 03 | 绑定成功展示版本号 | `已绑定分析版本 #8（CONFIRMED）` |
| 04 | 刷新后仍在 | PASS |
| 05 | 无 JS 异常 | PASS |

**数据库**：`quote_versions(3) → source_analysis_version_id=8, snapshot=CONFIRMED`；`tender_analysis_versions(8)=CONFIRMED`。

## 4. 遗留

- 绑定未做"分析版本被 supersede 后报价失效"的再校验（`analysis_superseded` 字段已存在，锁定/评审环节有校验）
- 未支持 `item_links`（分项→分析条目逐条绑定）的 UI
