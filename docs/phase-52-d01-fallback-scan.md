# Phase 52 — D-01 兜底候选扫描（标记，不执行）

> 授权依据：`docs/authorization-decisions-v1.2.md` **D-01** 及其
> **2026-10-26 补充条款**（用户裁定三项参数）。

## 1. 用户裁定的三项参数

| 参数 | 裁定值 | 影响 |
| --- | --- | --- |
| 超时阈值 | **10 分钟** | 与既有 `LEASE_TTL_MINUTES` 一致，不引入第二套超时 |
| 接手方式 | **仅标记 + 人工触发** | 扫描只产候选清单，**绝不自动执行**（不会自动产生 AI 成本） |
| 租约冲突 | **lease 未过期不可接手** | 即使看起来卡住，只要外部 lease 未来到期就不列候选（宁可慢，不可双执行） |

## 2. 实现

| 组件 | 内容 |
| --- | --- |
| 判定 | `platform_fallback.classify(attempt, now)` → `unclaimed_timeout` / `lease_expired` / `None` |
| 扫描 | `platform_fallback.evaluate_candidates(db, tenant_id)` —— **只读** |
| 端点 | `POST /api/external-dispatch/fallback-scan`（仅人工/控制面；写 1 条 `fallback_scan` 审计） |
| 接管 | `platform_executor` 仅在外部 **lease 已过期** 时允许接管，并额外记 `fallback_takeover` |

### 四类判定的边界（全部有单测）

| 情形 | 判定 |
| --- | --- |
| `READY`/`DISPATCHED` 且创建 < 10 分钟 | 不候选 |
| `READY`/`DISPATCHED` 且创建 ≥ 10 分钟 | `unclaimed_timeout` |
| `CLAIMED`/`RUNNING` 且 lease **未过期** | **不候选**（无论创建多久） |
| `CLAIMED`/`RUNNING` 且 lease 已过期（或无 lease） | `lease_expired` |
| `executor_kind=platform` / `SUBMITTED` / `FAILED` / `CANCELLED` | 不候选 |

### 为什么扫描要写审计

扫描本身不改状态，但它产出的是「外部执行器失联」的判断——这类判断**事后要能被追溯**
（谁在什么时候扫出过哪些卡住的派发）。因此写一条 `fallback_scan`，
detail 记 `count=` 与 attempt id 列表（截断 400 字符）。

### 为什么「接管」要独立 action

`execute_internal` 表示「平台执行」，而 `fallback_takeover` 表示「平台**顶替失联的外部执行器**」。
两者运营含义不同：前者是常态、后者是事故恢复。混在一个 action 里会让「外部失败率」
和「平台自有执行量」都算不准。

## 3. 与 Phase 49 的衔接（一处语义修正）

Phase 49 的守卫是「外部 CLAIMED/RUNNING → 一律 409」。按本次裁定，改为
**lease 未过期 → 409；lease 已过期 → 允许接管并留痕**。
对应地，Phase 49 的 `test_external_claimed_attempt_is_rejected` 补了「有效 lease」前置
（否则按新规则它应当被允许接管）——**这是规则变更带来的用例同步，不是放宽断言**。

## 4. 未做（诚实边界）

1. **不自动执行**：按裁定，本 Phase 不做定时器/后台任务自动接手。若将来要自动，
   需再裁定「自动执行的成本上限与告警阈值」。
2. **不通知**：候选清单只通过 API 返回，暂不推送告警（告警通道是独立需求）。
3. **不做批量接管**：一次只能对一个 dispatch 调 `execute-platform`，
   避免一个误操作把大量卡住任务一次性跑掉。

## 4.1 CI 首轮失败与处置（诚实记录）

push `a2a5d53` 的 CI run **40247284058**：`test` job 的 **Strict test** 步骤失败，
失败用例是既有套件 `test_w2_a06_post_fix.py::TestRetry::test_backoff_enforced_then_released`
（`DID NOT RAISE HTTPException`）。本地全量与单跑（含 `-W error`）均通过。

**根因**：该用例把 `attempt.updated_at` 设为 `datetime.now()`，而 `RetryPolicy` 的首个
backoff 只有 **1.0 秒**。在负载较高的 CI runner 上，「设置时间 → 调用 retry」之间
耗时超过 1 秒时，backoff 条件被满足 → 不再拒绝 → 偶发假失败。属**时间竞态**，
与本次兜底扫描逻辑无关（Full regression 同机前一步通过，Strict 复跑才命中）。

**处置**：把 `updated_at` 设为**未来 5 秒**，使 `elapsed` 恒为负（必然 < backoff），
**断言保持不变**（仍要求必须因 backoff 被拒）。这是消除非确定性，不是放宽校验。

## 5. 门禁

- 新增 `tests/test_phase52_fallback_scan.py`（9 例）：classify 五类边界（含 lease 有效拦截）、
  扫描标记不执行（状态不变 + 仅 1 条候选）、有效 lease 不列候选、非人工 403、
  过期 lease 允许接管且留痕 `fallback_takeover`、有效 lease 拒绝执行 409。
- 回归：`phase49_platform_executor` / 外派 pipeline / identity_boundary / 审计守卫 全绿。
- 后端全量回归：**2853 例 collected，无失败**（24m21s）。
- CI：
  - 首轮 push `a2a5d53` → run **40247284058** `failure`（Strict 的 backoff 时间竞态，见 §4.1）；
  - 修复后 push `a0c8ccc` → run **40248796735** `success`（分类器判为后端改动：
    `test` 全绿，browser-e2e / frontend-test / test-postgres 按设计跳过）；
  - **Phase Seal FULL 复验** → run **40250192143** `success`，
    六 job 全绿（classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）。
