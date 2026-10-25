# Phase 49 — D-01 平台内置 Executor（控制面触发式）

> 授权依据：`docs/authorization-decisions-v1.2.md` **D-01**（用户裁决「引入真实内置
> executor」，外部执行器由唯一通道降为可选通道）。本 Phase 落地**第一段**：控制面触发的
> 平台执行（含全部四条实施约束）。**自动兜底调度未做**（见 §5，需另行裁定触发策略）。

## 1. 实现

| 组件 | 内容 |
| --- | --- |
| 数据模型 | `ExternalExecutionAttempt.executor_kind`（`platform` / `external`，默认 `external`，`server_default`） |
| 迁移 | `alembic/versions/141001_attempt_executor_kind.py`（幂等 inspect + batch，SQLite/PG 通用；临时库实测 upgrade head 通过） |
| 服务 | `platform_executor.execute_dispatch_platform(db, tenant_id, dispatch_id, user, ai_service=None)` |
| 端点 | `POST /api/external-dispatch/{dispatch_id}/execute-platform`（控制面，仅人工触发） |
| 审计 | `execute_internal`（成功）/ `execute_internal_failed`（失败），`entity_type=external_attempt` |

### 执行流程（复用既有语义，不新建第二权威）

1. 载入 dispatch → 最新 attempt → `AITaskPackage`；校验归属租户。
2. **状态守卫**：`SUBMITTED` → 409；外部已 `CLAIMED/RUNNING` → 409（防双执行）；
   `FAILED` → 409（引导用 retry 建新 attempt）。
3. **能力解析**：`task_input.capability`，否则 `TASK_CAPABILITY[task_type]`
   （复用 launcher 的映射，不新建第二份）。缺失 → 422「平台不猜测任务类型」。
4. **诚实预判**：`ai_service.is_available(capability)` 为假 → 422，
   **且不改 attempt 状态、不产生任何假进度**。
5. **抢占并执行**：`executor=platform`、`executor_kind=platform`、`status=RUNNING`、
   lease = 10 分钟（与外部执行器同一 `LEASE_TTL_MINUTES`）→ 真实 `svc.generate(...)`。
6. **产物落 Human Gate**：任务包绑定 `job_id` 时推进
   `PENDING → RUNNING → AWAITING_REVIEW` + `set_job_result`；attempt → `SUBMITTED` + digest。
7. 响应显式声明 `external_result_is_final: false`、`requires_human_review: true`。

## 2. 四条约束逐条对照

| 约束（D-01 原文） | 落地 | 证据 |
| --- | --- | --- |
| 不得绕过 Human Gate | 产物只进 `AWAITING_REVIEW`，不调用 `result_pipeline`、不写 Final | `test_execute_success_keeps_human_gate_and_marks_platform` 断言 job 状态与 `external_result_is_final=False` |
| 必须区分 `executor_kind` | 新列 + 执行时写 `platform` | 同测试断言 `executor_kind` / `executor` 均为 `platform` |
| 平台执行审计 `execute_internal`，非 `submit` | 服务层写 `execute_internal` | 同测试断言该租户 `external_attempt` 审计中**不存在** `submit` |
| 沿用既有 lease / retry，不引入第二套重试 | lease 同一 TTL；失败落 `FAILED` 交给既有 `/attempts/{id}/retry` | `test_failure_falls_into_existing_retry_channel` |

### 一处必要的例外（已明确记录）

`/attempts/{id}/retry` 原本是**执行器数据面**，人类会话一律 403。
平台执行由人工触发，若其失败也禁止人工重试，则「平台执行一旦失败就无人可救」。
故：**仅当 attempt 的 `executor_kind == "platform"` 时**允许人类会话调用 retry；
外部 attempt 仍严格 403（既有测试继续覆盖）。这是对门禁的最小扩展，不是放宽。

## 3. 未做（诚实边界）

1. **自动兜底调度**：不做「超时无人领取则平台自动接手」的定时器/扫描器。
   这涉及触发策略（超时多久、是否需人工确认、与外部 lease 的竞态），需另行裁定。
2. **前端入口**：无 UI 按钮，本期只提供 API。
3. **提案章节执行**：`proposal_generation` 已有独立的 `execute-internal` 通道，
   不复用本执行器（避免两套内部执行语义打架）。

## 4. 门禁

- 新增 `tests/test_phase49_platform_executor.py`（5 例）：
  成功路径（Human Gate / 执行者标注 / 审计区分）、能力不可用诚实拒绝、
  外部已领取 409、失败后 retry 可达、非人工触发 403（函数直调）+ HTTP 401。
- 迁移实测：临时库 `alembic upgrade head` → `141001` 成功，列存在。
- 回归：`external_dispatch_pipeline` / `external_dispatch_identity_boundary` /
  `phase28_external_executor` / `business_ai_launcher` / `phase42_audit_coverage` 全绿。
- 守卫：`execute_platform` 的审计在服务层，按既有 `SERVICE_LAYER_AUDIT` 机制登记
  链路证明（route → `execute_dispatch_platform` → `execute_internal`），不重复写路由审计。
- 后端全量回归：**2828 例 collected，无失败**（24m14s）。
- CI（push `4de6c04`）：run **40174317955** 六 job 全 success
  （classify / docs-gate / test / **test-postgres（含迁移 141001）** / frontend-test /
  **browser-e2e**）；docker-build run **40174317978** success。
