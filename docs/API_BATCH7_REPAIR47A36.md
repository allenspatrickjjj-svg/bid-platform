# REPAIR-47A-36 — Agent 治理生产路径审计写入点补齐

> 状态：**COMPLETED**（2026-12-24）
> 来源：`REPAIR-47A-32` F-6（`AgentAuditCenter.record_event` 持久化已修复，但生产路径无调用点）。

## 1. 修复内容

| 文件 | 改动 |
|---|---|
| `backend/agent_governance/agent_governance.py` | `_log_state_transition`（原 `pass`）→ `AgentAuditCenter.record_event(AGENT_STATE_CHANGE)`（details：previous/new/reason）；`_log_policy_change`（原 `pass`）→ `record_event(POLICY_UPDATED)`（仅 `changed_fields` + previous/new，JSON-safe）；`update_policy` 在改写前快照 `previous_policy`（原实现把已改写的 `current.__dict__` 当 previous） |
| `backend/agent_governance/policy_engine.py` | `log_validation_result`（原 `pass`）→ `record_event(POLICY_VALIDATION_PASSED / FAILED)`（details：execution_id/allowed/violations/checks/constraints，actor=system）；`validate_pre_execution` 在成功与 `PolicyViolation`/`PermissionError` 失败路径均调用它（失败先记审计再上抛，fail closed） |
| `backend/tests/test_repair47a36_agent_audit_writes.py` | 新增 4 例：状态迁移审计落库、policy 变更 previous 快照与字段过滤、validation passed/failed 事件、审计存储失败不吞异常且不落行 |

## 2. 验证

- 新测试 4 passed；`backend/agent_governance/__tests__` **36 passed**（`-W error` + CI 三忽略）。
- 事件落库复用 `AgentAuditCenter.record_event → ai_execution_events`（append-only + integrity_hash + 租户隔离），不新建表/迁移。

## 3. 诚实边界

- `AgentGovernanceManager.transition_state` / `update_policy` 目前**无生产路由调用方**（仅内部/policy_engine 使用）；本轮补齐的是生产写入方法本身，
  不声称已覆盖外部 Agent 运行时全部生命周期事件（如 task 级执行开始/完成仍由执行域审计表负责）。
- `get_policy` 为当前阶段的模拟默认策略（未持久化 Policy 表）；`update_policy` 变更仍为内存对象，审计事件已真实落库。
- 未在真实 PostgreSQL 另测；以 CI SQLite 全量回归为门禁。

## 4. CI 门禁与前置依赖

- 首次真实 CI（run `51570359852`，`81ee42f`）`test` job 失败 4 例：`test_repair47a36_agent_audit_writes.py`
  期望审计行 1 实得 0。根因：`backend/agent_governance/audit_center.py` 的持久化实现（`REPAIR-47A-32` WIP，
  `record_event → ExecutionPersistenceService.persist_audit_event`）在工作树未提交，HEAD 上仍是内存版。
- 前置提交 `b300035`：仅 `backend/agent_governance/audit_center.py`（+185/−51），不夹带其它 WIP；
  `test_repair47a32_audit_persistence.py` 22 passed。
- 重跑 CI（run `51573111925`，`b300035`）：**conclusion=success**。`test` job Full regression
  **4095 passed, 1 skipped**；Strict（`-W error`）**4095 passed, 1 skipped**；Compile 通过；
  classify 判定 FAST（`browser-e2e` / `test-postgres` / `frontend-test` skipped，因改动仅 backend + tests + docs）。
