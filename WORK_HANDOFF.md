# BID-PLATFORM WORK HANDOFF

## Ownership

Previous Writer: Codex

Current Writer: WorkBuddy

Handoff Status: ACTIVE

Reason: Codex 额度耗尽于 Phase 10.4-C 收尾；WorkBuddy 接管，完成 10.4-C 与 10.4-D 第一步

## Repository

- Repository: `D:\bid-platform\bid-platform`
- Branch: `master`
- Baseline HEAD: `b26f624`（V1.0-51 身份解析器已提交）
- Working tree: CLEAN（V1.0-52 提交后）

## Current Work

- Task: Phase 10.4 — Identity / Agent linkage
- Sub-stage: **10.4-C COMPLETE**；**10.4-D 第一步（解析器）COMPLETE**；
  **10.4-D 收尾（绑定签发 + 生命周期审计）COMPLETE（V1.0-52）**
- Base HEAD: `84450f7`（承接时 Codex 的 dirty tree 已并入 `d3e8ecd`）
- Last Successful Action: V1.0-52 绑定签发 + 审计全量门禁通过（866 passed）并独立提交

## Next Exact Step

Phase 10.4 → AI Agent 联动前置已完成（身份桥 schema + 解析器 + 绑定签发/审计）。
下一步 = 把 `resolve_principal` 接入 Workflow → Agent 工具身份上下文，且**不得**把
TenantUser 语义塞进 `WorkflowExecutionContext.user_id`（该字段仍承载 legacy `User.id`）。
绑定签发入口**必须**走 `identity_binding.py`，**不得**复用 `routers/tenant.py` /
`routers/rbac.py` 现有入口（二者仅 `require_password_current`，越权面）。

## Completed In Current Task

- V1.0-49 committed as `8966977`（结构化日志 + TraceID，Phase 11.1）。
- Phase 10.4 discovery committed as `84450f7`。
- **V1.0-50 committed as `d3e8ecd`（Phase 10.4-C 身份桥 schema 基础）**：
  `legacy_user_memberships.tenant_user_id`（可空）+ `UNIQUE(tenant_user_id)`
  + 复合外键 `(tenant_user_id, tenant_id) → (tenant_users.id, tenant_users.tenant_id)`；
  `tenant_users` 增 `UNIQUE(id, tenant_id)` 作为引用目标；迁移 `104c001`
  （append-only、inspect 后幂等、`downgrade` 非破坏性）；3 项测试。
- **V1.0-51 committed as `b26f624`（Phase 10.4-D 第一步 服务端解析器）**：
  `backend/identity_bridge.py` 纯只读——`resolve_principal()` /
  `require_principal()` / `principal_id()`，失败语义全量 fail closed；
  18 项测试。**解析 ≠ 授权**：不返回权限集合、不创建任何角色/成员关系。
- **V1.0-52 committed（Phase 10.4-D 收尾：绑定签发 + 生命周期审计）**：
  `backend/identity_binding.py`（写入侧，**唯一**允许写
  `LegacyUserMembership.tenant_user_id` 的通道）：`bind_principal` /
  `revoke_binding` / `binding_events`；授权 = 管理员 + 目标租户成员 + 重新认证口令 +
  **禁自我签发（防提权）**；每次动作向 `identity_binding_events`（append-only，
  `tenant_user_id` 故意不设 FK 以留存历史）追加审计行；撤销只新增 `revoke` 事件，
  不删不覆盖。迁移 `104c002`：`legacy_user_memberships` 补 `bridge_bound_at` /
  `bridge_bound_by`（含到 `users` 的 FK）+ 新审计表；**downgrade 对称**（drop 表 +
  列 + FK），满足"downgrade base 清空全部业务表"不变式。基线表数 53 → 54。
  **866 passed**（839 + 27 身份测试；65 文件；0 失败）。

## Validation

- 全量回归：**866 passed**（V1.0-51 基线 839 → +27 身份测试；65 文件；0 失败），junit `failures=0 / errors=0 / skipped=0`。
- Strict（`-W error` + 3 例外）：exit 0。
- `configure_mappers()` 无歧义；关系 JOIN 走复合外键两列。
- `compileall` exit 0；`git diff --cached --check` exit 0；敏感扫描无匹配。
- **CI 三道门禁全绿（V1.0-52 + fix）**：
  - `test` = success（SQLite 866 passed）
  - `test-postgres` = success（PG 全新库 migration + schema/ORM 零漂移 + downgrade 重建 + 种子幂等）
  - `docker-build` = success
  - run `34659001714`（CI）/ `34659001721`（docker-build）。test-postgres 通过即证明
    复合外键与 104c002 schema 在 PostgreSQL 上同样成立。
- 真实开发库：54 表不变，`alembic_version=104c002`，存量 `tenant_user_id` **均为 NULL**
  （无自动绑定/授权）。

## Exact Resume Point

**Phase 10.4-D 收尾 — 绑定签发与生命周期审计**：

1. **绑定签发**：仅特权管理动作 + 重新认证 + 审计；**禁止**请求体/共享 token 自声明。
   **不得复用** `routers/tenant.py` 与 `routers/rbac.py` 的现有入口——二者在
   `PROTECTED` 但不在 `LEGACY_ROUTERS`，只挂 `require_password_current`，
   任何已登录 legacy 用户即可建 TenantUser / 建角色 / 绑权限（既有越权面）。
2. **生命周期与审计元数据**：issued / verified / active / revoked；吊销后使
   相关会话授权上下文失效。
3. 之后才允许把解析结果接入 Workflow → Agent 工具身份；**不得**把 TenantUser
   语义塞进 `WorkflowExecutionContext.user_id`（该字段当前承载 legacy `User.id`）。

## Blockers

NONE。身份桥裁决已批准，10.4-C / 10.4-D 第一步已落地。

## Frozen Boundaries

- AI chain, Provider != Model, SecretResolver contracts。
- Tenant isolation, RBAC, platform_admin system scope。
- MCP Authentication → Authorization → Task Scope → Business Service boundary。
- Recommendation != Final; only Human Accept produces Final。
- Knowledge Gate and server-verified RAG citation rules。
- Single ACTIVE WRITER; no destructive Git operations or unknown-change overwrite。
- 10.4-C / 10.4-D 第一步范围内：不改任何既有外键指向，不接运行时，
  不自动建 Organization / Membership / 角色 / TenantUser。

## Handoff Timestamp

2026-09-12 +08:00 — V1.0-52（10.4-D 绑定签发 + 生命周期审计）完成并提交；下一步接入 Workflow→Agent 工具身份
