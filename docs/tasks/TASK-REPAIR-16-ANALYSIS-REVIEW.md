# TASK-REPAIR-16 — 技术分析条目评审入口

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE** |
| 时间 | 2026-12-05 10:00–11:05 |
| 前置 | REPAIR-14 发现：分析版本卡在 PENDING_REVIEW，确认恒 409 |

## 1. 缺口

`POST /api/analysis-versions/{id}/confirm` 要求所有条目已评审，否则 409 并列出
`item_ids`。但 UI（`/analysis/{business|technical|price}`）只读展示条目，
**没有任何评审按钮** → 用户永远无法让版本进入 CONFIRMED。

## 2. 实现（未新增后端接口，复用既有 PATCH）

| 层 | 改动 |
|---|---|
| 前端 | `AnalysisCenter.tsx`：条目卡片增加「通过 / 驳回」，`PENDING_REVIEW` 时显示；调用既有 `api.editAnalysisItem(id,{status},TENANT)`；`reloadKey` 触发重新拉取 |
| 后端 | 无改动（`PATCH /api/analysis-items/{id}` 本就支持 `status=CONFIRMED/REJECTED`，受生命周期与版本状态约束） |

## 3. 验收

**Chromium 4/4**（全新招标 12 + 版本 12，避免受已确认版本干扰）

| # | 断言 | 结果 |
|---|---|---|
| 01 | technical 域条目评审后无待评审按钮 | clicked=1 remain=0 |
| 02 | business 域同上 | clicked=1 remain=0 |
| 03 | 两域评审完成后版本 confirm | **200 CONFIRMED**（此前 409） |
| 04 | 无未捕获 JS 异常 | PASS |

脚本：`.tmp/repair16/verify-review2.js`

**后端测试 2 passed**：`backend/tests/test_repair16_analysis_review.py`
- 未评审 → confirm 409（含 PENDING_REVIEW 提示）
- 逐条 CONFIRMED → confirm 200
- 驳回（REJECTED）同样解除阻塞

## 4. 过程中发现的两个测试陷阱（非产品缺陷）

1. 页面招标下拉是页面内第 2 个 `<select>`，第 1 个是顶栏项目选择器（value 为 project_id）
   → 直接 `.first()` 会选错，导致"页面无数据"的假象
2. 页面优先展示 **CONFIRMED 版本**；若该招标已有确认版本，新建的 PENDING 草稿不会显示
   → 复验必须换新招标，否则永远看到旧确认版本

## 5. 遗留

- 条目只支持"整条通过/驳回"，不支持逐字段批注
- REJECTED 条目不会回流为新的分析条目（是否需要派生任务待产品确认）
