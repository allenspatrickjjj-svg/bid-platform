# REPAIR-44 — 全平台项目上下文与跨模块数据一致性

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE（发现并修复 1 处 P1；其余为验证）** |
| 时间 | 2026-12-06 10:09–10:50 |
| 基线 | HEAD `f41e77c`，dirty 274，迁移 144031 |

## 1. 上下文实现核查

`store/projectStore.ts`：唯一当前项目状态，只存 id + tenantId 绑定，持久化 `bid.currentProjectId`；
换租户时旧项目失效（`readStored` 校验 tenantId）。

`hooks/useProjectScope.ts`：**路由优先 > store**，两者皆无返回 null（禁止回退第一个项目）。

静态扫描结果：
- 硬编码 `projectId = 1..5`：**0 处**
- 页面自行维护 project state 且不接 store/路由：**0 处**

## 2. 发现并修复（P1）

**问题**：顶栏切换项目时对"无项目段页面"只 `dispatchEvent('bid:project-changed')`，
但**全仓没有监听者**；`AITaskCenter` 又用自己的 `useState` 存项目筛选，
导致顶栏切项目后该页仍显示上一个项目的任务。

**修复**：`AITaskCenter` 改为订阅 `useProjectStore`（读写同一状态），
顶栏与页面内下拉都写 store，二者天然同步。

## 3. 三项目真实验收（Chromium + 真实 API）

| # | 场景 | 结果 |
|---|---|---|
| A | 直接进入 `/project/21`，驾驶舱加载项目 21 | PASS |
| B | 顶栏切到项目 12（无项目段页面），任务列表变 5 条、筛选值=12 | PASS |
| C | 再切项目 20，列表变 2 条（无残留） | PASS |
| D | 刷新后项目=20、数据=2 条 | PASS |
| E | 直接 URL `/project/12` 覆盖 store（store=12、选择器=12） | PASS |
| F | 交付页：项目 12 无 R30 交付包，切 21 后出现「R30 交付包」 | PASS |
| G | 无 JS 异常 | PASS |

**7/7 PASS**；服务端过滤仍是唯一隔离手段（页面只传 project_id 参数）。

**单测**：`useProjectScope.test.ts` **5 passed**（resolveScope 路由/store/空态）。

## 4. 跨模块一致性

复用 REPAIR-40 的 `/api/jobs/{id}/chain`：job → project/tender → 分析/方案/报价/交付/复盘
均按真实外键聚合（已验 1:1:1:1:1）。本轮未发现新的孤立关联。

## 5. Canonical / Legacy 现状（ADR-H）

| 表 | 平面 | 读取方 | 写入方 | 状态 |
|---|---|---|---|---|
| `biz_projects` | canonical | 项目/驾驶舱/交付/复盘 | 项目 API、导入提交 | 主平面 |
| `tenders` | canonical | 全链路 | 招标 API、导入提交 | 主平面 |
| `canonical_entity_links` | 桥 | `routers/projects.py` 取 legacy 集合 | 人工维护 | 覆盖不完整 |
| `projects` | legacy | legacy 看板、结果 | 旧接口 | 冻结写（Phase 32） |
| `bid_results` | legacy | 旧结果页 | 旧接口 | 0 行（未使用） |
| `bid_tasks` / `products` / `cost_quotes` | legacy | 旧看板 | 旧接口（部分冻结） | 保留 |

**未做**：任何数据迁移、双写、按 ID 相等补映射（ADR-H 禁止）。

## 6. 未验证

- 跨租户浏览器切换（本轮用 admin 单租户；隔离由 pytest `test_repair39/40` 覆盖，标引用非本轮 PASS）
- 20 个模块逐一"切项目→数据变化"（抽验 3 个页面：AI 任务、交付、驾驶舱）
