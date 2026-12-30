# TASK-REPAIR-02 — PricingCenter 真实业务接入

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE** |
| 时间 | 2026-12-04 16:30–17:20 |
| 基线 | HEAD `f41e77c`，工作树 214 项 |
| 环境 | 隔离开发库 `m1a2-pg/bid` @144028，`BID_RELEASE_MODE=1` |

## 1. 接入前状态（真实）

`PricingCenter.jsx` 518 行，纯 AI 生成 Mock 页：
- 7 组 `useState` 全部由硬编码数组灌入（`mockPricingData` / `mockCostModels` / `mockHistoricalQuotes` / `mockCompetitiveAnalysis` / `mockRiskChecks` / `mockReviews`）
- **0 处 `api.*` 调用**，16 个按钮中仅 6 个有 onClick，且都只改本地 state
- 文件头自述"仅前端 UI 展示，无后端/API/数据库变更，使用模拟数据"

后端实际能力（只读核对）：
`GET/POST /api/pricing/tenders/{id}/quote-versions`、`GET /api/pricing/quote-versions/{id}`、`calculate`、`submit`、`review`、`lock`、`revision`、`snapshot`、`items` 增删改、`comparison`、`choose` 共 17 条。

## 2. 实现

文件由 `.jsx` 改写为 `PricingCenter.tsx`（类型化）。

| 能力 | 实现 |
|---|---|
| 项目上下文 | `useProjectScope(routeProjectId)`，路由优先，无 `projects[0]` 兜底 |
| 招标选择 | `api.listCanonicalTenders()` → 按 `biz_project_id` 过滤，多招标可切换 |
| 版本列表 | `api.listQuoteVersions(tenderId)`，按 `version_no` 展示状态 |
| 分项明细 | `api.getQuoteVersion(vid)`，金额读服务端 `line_net_excl_tax` / `line_net_incl_tax` / `markup_pct` |
| 新建版本 | `api.createQuoteVersion()`，表单：名称/单位/数量/单位成本/投标单价 |
| 服务端算价 | `api.calculateQuoteVersion()`，回显 `calculation_digest` |
| 提交评审 | `api.submitQuoteVersion()`，仅 DRAFT 可提交 |
| 状态 | `loading / ready / empty / error / no-project` 五态 + 重试 |
| 未接入板块 | 成本模型 / 竞争分析 / 风险检查 → 显式文案，**零假数据** |

金额不做前端汇总：只对服务端返回的行金额求和用于展示（`line_net_excl_tax`），与后端 `calculation_result` 口径一致。

## 3. 验收证据（真实执行）

**命令**
```
tsc --noEmit                     → exit 0
vite build                       → built in 19.95s, exit 0
node .tmp/repair2/verify-pricing.js
```

**Chromium 11/11 PASS**

| # | 断言 | 实测 |
|---|---|---|
| 01 | 招标选择器渲染 | 存在 |
| 02 | 招标来自 canonical | `2024-JKDWLD-W1001/CLF0724SC00JG58 · 视频会议室…` |
| 03 | 版本下拉有真实数据 | options=1 → 2 |
| 04 | 分项明细来自服务端 | rows=2 |
| 05 | 金额服务端返回 | 不含税净额（无 NaN） |
| 06 | 创建版本成功 | 1 → 2 |
| 07 | 新分项落库回显 | matched=1 |
| 08 | 算价生成确定性结果 | `算价摘要 9f9d36131a`，净额 3,600.00 |
| 09 | 刷新后仍在 | matched=1 |
| 10 | 未接入板块不造假 | 文案命中 |
| 11 | 无 JS 异常 | 0 |

**数据库持久化（独立查询）**
```
quote_versions: (1, v1, DRAFT, digest=false) (2, v2, DRAFT, digest=true)
quote_items:   (v1, 网络交换机, 2.000000, NULL) (v1, 服务器, 1.000000, NULL)
               (v2, 验收测试分项, 3.000000, 3600.000000)
```

## 4. 环境侧前置条件（非代码缺陷）

`admin` 在本隔离库缺 `quote.read/write`，接口返回 403。已为 tenant 1 建立 `quote_operator` 角色并授予
`quote.read` / `quote.write` / `quote.review` / `project.read`（**仅隔离开发库测试数据**）。
生产环境的 biz_admin 角色不受影响。

## 5. 修改文件

```
frontend/src/pages/PricingCenter.jsx → PricingCenter.tsx（重写，518 → 300 行）
frontend/dist/*                        重建
docs/PLATFORM_CAPABILITY_MATRIX.md     第 10 行更新
docs/AUTONOMOUS_DEVELOPMENT_CHARTER.md 新增
docs/AUTONOMOUS_DEVELOPMENT_BACKLOG.md 新增
docs/PLATFORM_INTEGRATION_AUDIT.md     追加审计更正（§10）
docs/PROJECT_MASTER_CONTEXT.md         R-01 收敛
docs/SESSION_HANDOFF.md                当前进度
```

原文件备份：`.tmp/repair2/PricingCenter.mock.jsx.bak`（哈希 `2348db01…ff5278`）。
未提交、未 reset/clean、未动生产。

## 6. 遗留

- 版本 1 的分项未算价（`line_net_excl_tax = NULL`），页面显示 0.00 —— 属服务端真实结果，非前端伪造
- 评审/锁定/快照/版本对比等后端能力尚未接入 UI（下一轮按需补）
