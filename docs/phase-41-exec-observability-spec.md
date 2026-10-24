# Phase 41 — AI 执行可观测性（状态轮询 + 尝试日志）

> 依据：`docs/phase-31-v1.2-product-gap-discovery.md` §P2「状态轮询日志」。
> 性质：**无架构/产品裁决需求**的 P2 收口项（与 `平台 executor 兜底`〔A4〕等需裁决项分离）。

## 1. 缺口证据（改造前，只读核验）

| 事实 | 证据 |
| --- | --- |
| 全站前端**零轮询** | `grep -rln "setInterval" frontend/src/pages` → 空 |
| AI 任务页需手动刷新 | `AITaskCenter` 仅靠 `reloadKey` 手动触发 |
| 派发尝试仅一行摘要 | `Attempts：#1 READY / #2 RUNNING`，无时间/执行器/错误/租约 |
| 后端数据已齐备 | `/api/tenants/{tid}/jobs`、`/api/external-dispatches`（含 `attempts` 全字段）、`/api/tenants/{tid}/traces`、`/api/traces/{id}` |

结论：缺口在**前端呈现与刷新**，后端无需新增 API。

## 2. 交付内容

### 2.1 纯函数层 `src/execActivity.ts`

- `POLL_INTERVAL_MS = 10000`（与后端 projection 读代价匹配）。
- `isTerminalStatus` / `hasActiveWork`：**同时覆盖两套状态词表**——
  内部 `AIJob`（`completed/failed/cancelled`）与外部派发/尝试（`PROCESSED/DEPOSITED/EXPIRED` 为终态；
  `SUBMITTED/LEASED/RUNNING/READY` 仍会流转），统一大小写后判定。
- `attemptLabel` / `attemptTone` / `describeAttempt` / `sortAttempts`：未知状态**不猜**为成功/失败。
- `pollStatusText`：三态文案（自动刷新中 / 无进行中暂停 / 已关闭）均带最后更新时间。

### 2.2 `AITaskCenter` 页面

- **轮询**：仅当存在非终态工作时每 10s 拉取；`document.visibilityState === 'hidden'` 跳过；
  开关持久化于 `localStorage('ait.poll')`；卸载清理定时器；顶部同步条支持暂停 / 立即刷新。
- **尝试日志**：外部派发 `attempts` 由一行摘要改为明细表
  （尝试号 / 状态标签+色调 / 执行器 · 心跳 · 租约 · 错误备注），无附加信息时显式「无附加日志」。
- **权威不变**：不新增端点、不改 `AI Review / Score Simulation / Human Accept` 任一环节；
  页面仍显式提示「AI 结果 ≠ 最终版」。

## 3. 门禁

- 前端：`tsc --noEmit` 0 错；`vitest run` **314 passed**（新增 `execActivity.test.ts` 11 例）；
  `vite build` 成功。
- TD-13：新增 `ait-poll-*` / `ait-attempt-*` 语义类全部落 `styles.css`，零内联样式
  （`AITaskCenter.tsx` 在设计系统 CONVERGED 清单内，前缀 `ait-`）。
- 后端：未改动。
- CI 实跑（push `517b9a1`）：CI run **40073527816** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build run **40073527802** success。
- E2E 兼容性：`external-dispatch-ui.spec.ts` 仅断言「External Dispatch 执行契约」标题与说明文案，
  本次保留该面板与文案。

## 4. 剩余 P2/P3 —— 需裁决，未擅自实施

| 项 | 状态 | 原因 |
| --- | --- | --- |
| 平台 executor 兜底 | **ARCHITECTURE DECISION REQUIRED（A4）** | spec §10 明确：是否引入平台内置 executor「影响 dispatch 兜底语义」，须 Architecture Controller 裁决 |
| 真实模板库 | **PRODUCT DECISION REQUIRED** | 「真实」模板内容来源（客户上传 / 官方模板包 / 第三方库）与授权边界未定义，无法凭空造内容 |
| 真 AI 决策 | **PRODUCT DECISION REQUIRED** | 「决策」是否指 AI 参与 bid/no_bid 建议、且与 `bid.decision` 人工权威的边界未定义 |
| llm.py 收口 | **已完成（复核）** | `routers/biddoc.py` 已走 `generate_with_fallback("bid_doc_parse", …)`；Phase 40 已加 DEPRECATED + 允许清单守卫；仅 `routers/ai.py` 配置读写属产品功能 |
| P3 四项（生产部署·云迁移 / 多 executor 生态 / 供应商库 / 商机订阅） | 未启动 | 均需产品排期与外部条件，非工程可单方推进 |
