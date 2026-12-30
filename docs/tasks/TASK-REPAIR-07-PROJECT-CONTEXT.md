# TASK-REPAIR-07 — 全平台项目上下文统一

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE**（本批 5 个页面） |
| 时间 | 2026-12-04 22:30–23:10 |
| 基线 | HEAD `f41e77c` |

## 问题

| 页面 | 原实现 | 后果 |
|---|---|---|
| CommanderWorkspace | `useParams()` 取 id，不写 store | 切项目后顶栏/其它页面仍是旧项目 |
| ProjectDashboard | 同上 | 同上 |
| ScoringWorkbench | 同上 | 同上 |
| BidAgentCenter | `useState('1')` 硬编码 | 任意项目页都按 1 号项目显示 |
| ProposalCenter | `useState('1')` 硬编码 | 标题永远「项目 #1」 |

## 改动

统一改为 `useProjectScope(routeProjectId)`：路由 id 写回 `projectStore`（`bid.currentProjectId`），
store 为唯一当前项目来源；页面不再自持 projectId 状态。

## 验收（Chromium 8/8）

| # | 断言 | 结果 |
|---|---|---|
| 01 | `/project/12` → store=12 | PASS |
| 02 | `/projects/13/commander` → store=13 | PASS |
| 03 | 顶栏当前项目跟随 | PASS |
| 04 | 工作台保持项目 13 | PASS |
| 05 | 方案中心显示 `项目 #13`（非 #1） | PASS |
| 06 | Agent 中心项目正确 | PASS |
| 07 | 刷新后恢复 | PASS |
| 08 | 无 JS 异常 | PASS |

脚本：`.tmp/repair7/verify-scope.js`

## 遗留

- 其余项目级页面（ImportWorkspace 等）按需推进；Import 属会话维度，不强绑项目
- `BidAgentCenter` 的 `projectId` 目前仅用于展示，接口 `/api/bid-agents/tasks` 尚未支持项目过滤
