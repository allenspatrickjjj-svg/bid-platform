# TASK-REPAIR-06 — BidAICenter（AI 平台配置台）真实接入

| 项 | 内容 |
|---|---|
| 状态 | **COMPLETE**（可用部分真实接入；不可用部分显式标注） |
| 时间 | 2026-12-04 18:00–18:40 |
| 基线 | HEAD `f41e77c` |

## 1. 接入前

`BidAICenter.jsx` 376 行，三个 tab 全部为硬编码数组：
- `mockRecommendations` / `mockWinningCases` / `mockFailedCases`
- `useEffect(() => loadMockData())` 直接灌入
- 11 个 `<button>` 中仅 3 个有 onClick，且只切 tab
- 是 14 个模块里**唯一仍在使用 Mock 业务数据**的页面

## 2. 能力边界确认（先查后做）

| Tab | 原内容 | 后端真实能力 | 结论 |
|---|---|---|---|
| 历史中标案例 | Mock | `GET /api/bid-knowledge/cases`（`bid_cases`，需 `knowledge.read`） | **接入** |
| 未中标案例 | Mock | `GET /api/bid-knowledge/failures`（`failure_cases`） | **接入** |
| AI 推荐 | Mock | 无对应服务（`templates/recommend`、`metrics` 返回 404，未在本路由注册） | **显式未接入** |

## 3. 实现

- 文件改为 `BidAICenter.tsx`，移除全部 mock 数组与 `loadMockData`
- 三个 tab：中标案例 / 未中标案例 / AI 推荐（未接入说明）
- 关键词筛选走 `?keyword=`（后端 `search_assets` 真实支持）
- 状态：`loading / ready / empty / error / not-implemented`，错误态带重试
- 「新增案例」「新增推荐」→ **disabled + title 说明缺失原因**，不再是无反应按钮
- 租户头改用 `bid.currentTenantId`（与 tenantStore 一致）

## 4. 验收

```
tsc --noEmit  → exit 0
vite build    → 13.45s, exit 0
node .tmp/v3/verify-ai.js
```

| # | 断言 | 结果 |
|---|---|---|
| 01 | 页面渲染 | PASS |
| 02 | 中标案例来自真实接口 | PASS（DB 插入 `CASE-V3-001` 后页面显示该行） |
| 03 | 未中标 tab 切换 | PASS（空态） |
| 04 | AI 推荐显式未接入 | PASS |
| 05 | 无旧 Mock 内容 | PASS |
| 06 | 无后端入口 disabled+原因 | PASS（3 个） |
| 07 | 无 JS 异常 | PASS |

**7/7 通过。**

## 5. 测试数据

`bid_cases` 插入 1 行（tenant 1, project 12, `CASE-V3-001`, 政务, ACTIVE/APPROVED）用于验证真实渲染。
该数据仅存在于隔离开发库。

## 6. 修改文件

```
frontend/src/pages/BidAICenter.jsx → BidAICenter.tsx（重写，376 → 200 行）
frontend/dist/*                      重建
docs/PLATFORM_MODULE_REGISTRY.md     第 13 行 + §4 运行时结果
docs/AUTONOMOUS_DEVELOPMENT_BACKLOG.md  REPAIR-06 → DONE
docs/SESSION_HANDOFF.md              当前进度
```

## 7. 遗留

- 「AI 推荐」需先定义召回与排序口径，属产品决策
- 知识资产写接口未接入 UI（新增案例按钮 disabled）
- 治理中心 404、导入页 403 属环境权限缺口，已记入队列（REPAIR-11/12）
