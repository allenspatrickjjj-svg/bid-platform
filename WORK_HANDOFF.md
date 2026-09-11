# BID-PLATFORM WORK HANDOFF

## Ownership

Previous Writer: Codex

Current Writer: WorkBuddy

Handoff Status: ACTIVE

Reason: Codex 额度耗尽于 Phase 10.4-C 收尾；WorkBuddy 接管完成 10.4-C 门禁与提交

## Repository

- Repository: `D:\bid-platform\bid-platform`
- Branch: `master`
- Baseline HEAD: `d3e8ecd`（V1.0-50 身份桥 schema 已提交）
- Working tree: CLEAN（提交后）

## Current Work

- Task: Phase 10.4 — Identity / Agent linkage
- Sub-stage: **10.4-C COMPLETE**；下一子阶段 10.4-D
- Base HEAD: `84450f7`（承接时 Codex 的 dirty tree 已并入 `d3e8ecd`）
- Last Successful Action: 10.4-C 全量门禁通过并独立提交

## Completed In Current Task

- V1.0-49 committed as `8966977`（结构化日志 + TraceID，Phase 11.1）。
- Phase 10.4 discovery committed as `84450f7`。
- **V1.0-50 committed as `d3e8ecd`（Phase 10.4-C 身份桥 schema 基础）**：
  - `models.py`：`legacy_user_memberships.tenant_user_id`（可空）+ `UNIQUE(tenant_user_id)`
    + 复合外键 `(tenant_user_id, tenant_id) → (tenant_users.id, tenant_users.tenant_id)`；
    `tenant_users` 增加 `UNIQUE(id, tenant_id)` 作为引用目标。
  - 迁移 `104c001`（append-only、inspect 后幂等、SQLite `batch_alter_table`、
    `downgrade` 非破坏性保留列与历史绑定）。
  - 新增 `tests/test_identity_bridge_schema.py`（3 项）：元数据契约 / 迁移行为 /
    ORM 按复合外键解析。

## Validation

- 全量回归：**821 passed**（V1.0-49 基线 818 → +3），junit `failures=0 / errors=0 / skipped=0`。
- Strict（`-W error` + 3 例外）：exit 0。
- `configure_mappers()` 无歧义；关系 JOIN 走复合外键两列。
- `compileall` exit 0；`git diff --cached --check` exit 0；敏感扫描无匹配。
- 真实开发库：54 表不变，`alembic_version=104c001`，3 行存量
  `tenant_user_id` **均为 NULL**（无自动绑定/授权）；迁移前备份
  `backups/bid_platform.db.pre104c001`（含 sha256）。

## Exact Resume Point

**Phase 10.4-D — 服务端身份解析器与绑定签发**，按迁移策略
Expand → Inventory/Bind → Verify → Dual-read → Enforce → Cleanup：

1. 服务端解析器：`resolve_principal(db, session_user, validated_tenant) -> TenantUser | None`；
   不确定、跨租户、已停用一律 `None`（fail closed）；**禁止**按 username/email/name 猜测。
2. 绑定签发：仅特权管理动作 + 重新认证 + 审计；**禁止**请求体/共享 token 自声明。
   注意：`routers/tenant.py` / `routers/rbac.py` 目前只挂 `require_password_current`
   （不在 `LEGACY_ROUTERS`），任何已登录 legacy 用户即可建 TenantUser / 建角色 / 绑权限
   —— 这是既有越权面，**绑定签发不得复用该面**。
3. 绑定生命周期与审计元数据（issued / verified / active / revoked）+ 吊销失效会话。
4. 之后才允许 Workflow 侧用解析结果构造 Agent 工具身份；**不得**把 TenantUser 语义
   塞进 `WorkflowExecutionContext.user_id`（该字段当前是 legacy User.id）。

## Blockers

NONE。身份桥裁决已批准，10.4-C 已落地。

## Frozen Boundaries

- AI chain, Provider != Model, SecretResolver contracts。
- Tenant isolation, RBAC, platform_admin system scope。
- MCP Authentication → Authorization → Task Scope → Business Service boundary。
- Recommendation != Final; only Human Accept produces Final。
- Knowledge Gate and server-verified RAG citation rules。
- Single ACTIVE WRITER; no destructive Git operations or unknown-change overwrite。
- 10.4-C 范围内：不改任何既有外键指向，不接运行时，不自动建 Organization /
  Membership / 角色 / TenantUser。

## Handoff Timestamp

2026-09-11 +08:00 — Phase 10.4-C 完成并提交；下一子阶段 10.4-D
