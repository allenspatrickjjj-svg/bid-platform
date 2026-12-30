# TASK-REPAIR-34A — 流程编排持久化架构设计（DESIGN_ONLY）

| 项 | 内容 |
|---|---|
| 状态 | **DESIGN COMPLETE / IMPLEMENTATION BLOCKED（未授权）** |
| 时间 | 2026-12-05 21:34–22:20 |
| 基线 | HEAD `f41e77c`，dirty 259，staged 0；Alembic 最新 **144031** |
| ADR | ADR-2026-12-05-A = **PROPOSED**（不得标 APPROVED） |
| 实施任务 | `REPAIR-34B = NEEDS_APPROVAL` |

> 本文档**只做设计**。未创建迁移、未改 `models.py`、未建表、未改 Phase 10.4、
> 未开放任何工具执行。文中表结构/接口均为待批方案。

---

## 1. 真实现状（只读核查结果）

| 对象 | 现状 |
|---|---|
| 路由 | `routers/workflow.py`：`GET /catalog`、`POST /validate`、`POST /run`、`GET /templates`、`POST /templates/{id}/instantiate`、`POST /confirmations/prepare`、`POST /confirmations/execute` |
| 引擎 | `bid_workflow.py`：动作注册目录、DAG 校验、确定性试运行；`instantiate()` 服务端权威；ID ≤64、name ≤120 |
| 持久化 | **无任何 workflow 表**；定义体不落库；试运行纯内存无副作用 |
| 执行 | `/run` 只跑注册表中的确定性动作，不写库、不调 Provider/MCP/HTTP |
| 写节点确认 | `AgentConfirmation`（models.py:109），凭据绑定 `definition_hash + run_id + node_id`；`/confirmations/prepare|execute` 两步走 |
| 权限 | 路由依赖 `require_legacy_tenant` + `require_password_current`；租户身份取会话，请求体身份字段忽略 |
| 审计 | `audit_ops.audit_write(db, tenant_id, entity_type, action, principal, entity_id, project_id, detail)`；`audit_logs.project_id → biz_projects` 真 FK |
| 迁移链 | `144031(down=144030)` 为 head；**不得修改历史迁移** |

**关键判断**：持久化设计必须**复用** `AgentConfirmation` 的"不透明凭据 + 坐标绑定"，
不能另造一套确认机制；否则会形成两个可绕过彼此的写通道。

---

## 2. 四类核心实体（设计）

### 2.1 `workflow_definitions` —— 流程定义（可变外壳）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | BIGINT PK | |
| `tenant_id` | INT FK→tenants NOT NULL | 租户隔离的第一道 |
| `owner_kind` | VARCHAR(16) NOT NULL | `TENANT` / `SYSTEM` / `PROJECT` |
| `biz_project_id` | INT FK→biz_projects NULL | 仅 `PROJECT` 时必填；其他为 NULL |
| `tender_id` | INT FK→tenders NULL | 适用时；必须与 biz_project_id 同租户 |
| `code` | VARCHAR(64) NOT NULL | 租户内业务键 |
| `name` | VARCHAR(120) NOT NULL | |
| `status` | VARCHAR(16) NOT NULL | DRAFT / PUBLISHED / ARCHIVED |
| `current_version_id` | BIGINT NULL | 指向已发布版本；循环 FK，DRAFT 时为 NULL |
| `created_by` / `updated_by` | INT FK→tenant_users | 由身份桥推导，禁止取请求体 |
| `created_at` / `updated_at` | TIMESTAMP NOT NULL | |
| `deleted_at` | TIMESTAMP NULL | 软删除；见保留策略 |

**约束**
- `UNIQUE(tenant_id, code)` where `deleted_at IS NULL`（部分唯一索引，软删除后允许同 code 重建）
- `CHECK (owner_kind='PROJECT' ⟺ biz_project_id IS NOT NULL)`
- `CHECK (owner_kind='SYSTEM' ⟹ tenant_id = SYSTEM_TENANT_ID)`（系统模板只属于系统租户，任何租户只读）
- `CHECK (tender_id IS NULL OR biz_project_id IS NOT NULL)`

**索引**：`(tenant_id, owner_kind, status)`、`(tenant_id, biz_project_id)`、`(tenant_id, tender_id)`

### 2.2 `workflow_versions` —— 不可变版本

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | BIGINT PK | |
| `tenant_id` | INT FK→tenants NOT NULL | 冗余但用于强制隔离（与 definition 双重校验） |
| `definition_id` | BIGINT FK→workflow_definitions NOT NULL | |
| `version_no` | INT NOT NULL | 同 definition 内自增 |
| `definition_hash` | CHAR(64) NOT NULL | 规范化 JSON 的 SHA256，与确认凭据同源 |
| `definition_json` | JSONB NOT NULL | 已通过引擎校验的 DAG 快照 |
| `status` | VARCHAR(16) NOT NULL | DRAFT / PUBLISHED / SUPERSEDED |
| `published_by` / `published_at` | INT / TIMESTAMP NULL | |
| `created_by` / `created_at` | INT / TIMESTAMP NOT NULL | |

**约束**
- `UNIQUE(definition_id, version_no)`
- `UNIQUE(definition_id, definition_hash)`（同内容不重复发布）
- **不可变**：`PUBLISHED` 行的 `definition_json` / `definition_hash` 禁止 UPDATE（DB 层触发器 `BEFORE UPDATE`，非仅应用层）

**索引**：`(tenant_id, definition_id, status)`、`UNIQUE(definition_hash)` 视需要

### 2.3 `workflow_runs` —— 执行实例

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | BIGINT PK | |
| `tenant_id` | INT FK→tenants NOT NULL | |
| `definition_id` / `version_id` | BIGINT FK NOT NULL | 必须属于同 tenant |
| `biz_project_id` / `tender_id` | INT NULL | 从定义快照复制，执行中不可改 |
| `idempotency_key` | VARCHAR(128) NULL | 重复提交返回同一 run |
| `status` | VARCHAR(16) NOT NULL | PENDING / RUNNING / SUCCEEDED / FAILED / CANCELLED |
| `input_json` / `output_json` | JSONB | |
| `error_code` / `error_message` | VARCHAR / TEXT NULL | 不写堆栈与密钥 |
| `created_by` | INT FK→tenant_users | |
| `started_at` / `finished_at` / `created_at` / `updated_at` | TIMESTAMP | |

**约束**
- `UNIQUE(tenant_id, idempotency_key)` where key IS NOT NULL
- `CHECK`：`RUNNING/SUCCEEDED/FAILED/CANCELLED ⟹ started_at IS NOT NULL`
- `CHECK`：`SUCCEEDED/FAILED/CANCELLED ⟹ finished_at IS NOT NULL`

**索引**：`(tenant_id, status, created_at DESC)`、`(tenant_id, biz_project_id)`、`(tenant_id, version_id)`

### 2.4 `workflow_run_nodes` —— 节点执行记录

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | BIGINT PK | |
| `tenant_id` | INT FK→tenants | |
| `run_id` | BIGINT FK→workflow_runs ON DELETE CASCADE | |
| `node_id` | VARCHAR(64) | 定义中的逻辑节点 id |
| `attempt` | INT NOT NULL DEFAULT 1 | 第几次尝试 |
| `status` | VARCHAR(16) | PENDING / RUNNING / SUCCEEDED / FAILED / SKIPPED |
| `input_digest` / `output_json` | CHAR(64) / JSONB | 输出不含密钥 |
| `error_code` / `error_message` | VARCHAR / TEXT NULL | |
| `confirmation_id` | INT FK→agent_confirmations NULL | 写节点走确认网关时绑定 |
| `started_at` / `finished_at` / `created_at` / `updated_at` | TIMESTAMP | |

**约束**：`UNIQUE(run_id, node_id, attempt)`；`CHECK (attempt >= 1)`

### 2.5 归属关系

| 类型 | 归属 | 可见性 |
|---|---|---|
| 租户级模板 | `tenant_id` = 本租户，`owner_kind=TENANT`，`biz_project_id=NULL` | 本租户全部项目可读 |
| 项目级流程 | `owner_kind=PROJECT` + `biz_project_id` | 同租户同项目；跨项目不可见 |
| 系统级模板 | `owner_kind=SYSTEM`，tenant_id = 系统租户 | **所有租户只读**，禁止复制成本租户可编辑定义（如需实例化必须显式 `fork` 到当前租户） |

统一规则：**服务端每次查询都带 `tenant_id`，项目资源再带 `biz_project_id`；不允许前端筛选代替服务端隔离。**

---

## 3. 状态机

### 3.1 定义

```
DRAFT ──publish(需有效版本)──▶ PUBLISHED ──archive──▶ ARCHIVED
  ▲                                  │
  └────────（不可回退）───────────────┘
```

- 非法：`PUBLISHED→DRAFT`、`ARCHIVED→*`（归档终态）
- `publish` 必须原子：生成新版本 + 写 `current_version_id` + 审计，同一事务
- 已发布版本不可改；后续修改派生新版本

### 3.2 执行实例

```
PENDING ──start──▶ RUNNING ──all nodes done──▶ SUCCEEDED
                       ├──any unrecoverable──▶ FAILED
                       └──cancel──▶ CANCELLED
```

- 非法：终态之间互转、`PENDING→SUCCEEDED`（必须先 RUNNING）
- **并发防重**：`SELECT ... FOR UPDATE` 锁 run + 状态条件更新
  `UPDATE ... SET status='RUNNING' WHERE id=? AND status='PENDING'`；影响行数 0 表示已被他人领取，直接返回
- **重复提交**：`idempotency_key` 唯一约束兜底；冲突返回既有 `run_id`（200）而非新建
- **取消**：只置 `CANCELLED` + `finished_at`，不物理删除节点记录；RUNNING 节点标记 `SKIPPED`
- **部分失败恢复**：从失败节点重试时**新建 attempt 行**，不改写原 attempt；原记录保留供审计
- **审计**：每次状态迁移调用 `audit_write(entity_type='workflow_run')`，含 before/after 状态

### 3.3 节点

```
PENDING ─▶ RUNNING ─▶ SUCCEEDED / FAILED / SKIPPED
                          │
                          └──retry──▶ 新 attempt 的 PENDING
```

- `SKIPPED` 用于：前置节点失败后的下游、取消时的在途节点
- 重试仅允许 `FAILED` 且 run 为 `RUNNING/FAILED`；`SUCCEEDED` 不可重试
- 每个 attempt 都必须有独立输出与审计

---

## 4. Phase 10.4 门禁（不可突破）

**持久化不等于获得执行权限。** 本设计下：

| 禁止项 | 保证方式 |
|---|---|
| MCP 执行 | 节点动作仍只能来自 `workflow_runtime` 注册目录；持久化层不新增动作类型 |
| 任意 HTTP | 同上；`definition_json` 中的 `action` 必须是注册名 |
| 自动调 AI Provider | run 执行器不接触 Provider；写节点仍必须走 `/confirmations/prepare|execute` |
| 绕过 RBAC | 所有端点继承 `require_password_current` + 租户/项目权限断言 |
| 任意代码执行 | 无脚本节点、无 eval、无模板注入代码 |
| 定义注入未授权工具 | 发布时用引擎重新构造并校验；`definition_hash` 与确认凭据绑定 |

未来若要开放工具执行，必须**另立 ADR**，并且同时具备：
身份桥（legacy User ↔ TenantUser）+ 工具白名单 + 逐次确认 + 审计四件套。

---

## 5. API 契约（设计，不实现）

通用约定：租户来自会话；请求体 `tenant_id` 仅作选择项；错误体统一 `{detail, error_code}`；
项目类接口先校验 `project.read/project.write`。

| # | 端点 | 请求 | 响应 | 权限 | 隔离 | 错误码 | 幂等 |
|---|---|---|---|---|---|---|---|
| 1 | `POST /api/tenants/{t}/workflows` | `{name, code, owner_kind, biz_project_id?, tender_id?}` | `{id,status:DRAFT,...}` | `project.write` | 项目归属校验 | 400 校验 / 403 / 409 code 冲突 | `code` 唯一；409 |
| 2 | `GET /api/tenants/{t}/workflows` | `?project_id=&status=&owner_kind=&limit=&offset=` | `{items,total}` | `project.read` | 租户 + 项目双过滤 | 403 | 只读天然幂等 |
| 3 | `GET /api/workflows/{id}` | — | 详情 + `current_version` 摘要 | 同上 | 资源自身租户 | 404 | 只读 |
| 4 | `PATCH /api/workflows/{id}` | `{name?, description?, definition?}` | 更新后的 DRAFT | `project.write` | 同上 | **409 非 DRAFT** | 乐观锁 `updated_at` |
| 5 | `POST /api/workflows/{id}/publish` | `{definition}` | `{version_id, definition_hash}` | `project.write` | 同上 | 400 引擎校验失败 / 409 同 hash 已发布 | 同 hash 返回既有版本 |
| 6 | `GET /api/workflows/{id}/versions` | `?limit=&offset=` | 版本列表 | `project.read` | 同上 | 404 | 只读 |
| 7 | `POST /api/workflows/{id}/runs` | `{version_id?, input, idempotency_key?}` | `{run_id,status:PENDING}` | `project.write` | 版本必须同租户 | 400/409 key 冲突 | **key 冲突返回既有 run** |
| 8 | `GET /api/workflow-runs/{id}` | — | 状态 + 节点摘要 | `project.read` | 同上 | 404 | 只读 |
| 9 | `GET /api/workflow-runs/{id}/nodes` | `?attempt=&status=` | 节点记录列表 | `project.read` | 同上 | 404 | 只读 |
| 10 | `POST /api/workflow-runs/{id}/cancel` | `{}` | `{status:CANCELLED}` | `project.write` | 同上 | 409 终态 | 终态重复调用返回现状 |
| 11 | `POST /api/workflow-runs/{id}/nodes/{node_id}/retry` | `{}` | `{attempt: n+1}` | `project.write` | 同上 | 409 条件不满足 | 同 attempt 不重复 |

**写节点的确认网关继续沿用现有** `/api/workflow/confirmations/prepare|execute`，
绑定 `definition_hash + run_id + node_id`，`workflow_run_nodes.confirmation_id` 只是外键留痕。

---

## 6. 迁移与回滚方案（未执行）

| 项 | 设计 |
|---|---|
| 新 revision | `144032_workflow_persistence.py`，`down_revision='144031'` |
| 历史迁移 | **绝不修改** 144001–144031 任何文件 |
| 表创建顺序 | definitions → versions → runs → run_nodes（FK 依赖顺序） |
| 系统模板 | 新增系统租户行由**显式 seed 脚本**写入，不在迁移里塞业务数据 |
| 空库初始化 | `alembic upgrade head` 一步到位，无手工 SQL |
| 现库升级 | 先备份 → upgrade → 检查约束名/索引 → 冒烟 `/api/workflow/catalog`（原有接口不变） |
| 兼容 | 原 `/validate`、`/run`、`/templates`、`/instantiate` **行为完全不变**；持久化是新增路径 |
| 降级 | `downgrade -1`：先删 run_nodes、runs、versions、definitions；**默认保留数据**：降级前把四表导出为 JSON 备份到指定目录，确认后才 DROP |
| 不可逆点 | 一旦有 `AgentConfirmation` 指向 `workflow_run_nodes`，降级必须人工确认（防止断链） |

---

## 7. 测试矩阵（实施阶段执行；标注必须 PG）

| 场景 | 验证点 | 必须 PG |
|---|---|---|
| 租户隔离 | A 租户查 B 的 definition/run → 404 | ✅ |
| 项目隔离 | 同租户 A 项目查 B 项目流程 → 空/404 | ✅ |
| 权限隔离 | 只读角色调用 publish/run → 403 | ✅ |
| 版本不可变 | UPDATE published version → DB 触发器拒绝 | ✅（触发器是 PG 特性） |
| 并发创建 | 同 (tenant, code) 8 线程 → 1×200 + 7×409（REPAIR-32 模式） | ✅ |
| 重复执行 | 同 idempotency_key → 同一 run_id | ✅ |
| 非法状态转换 | ARCHIVED→DRAFT、PENDING→SUCCEEDED → 409 | 否 |
| 节点失败恢复 | 新 attempt，旧记录不变 | ✅ |
| 审计完整性 | 每次状态迁移都有 audit_logs，principal 取身份桥 | ✅ |
| 历史版本 | publish 两次 → versions 2 行，旧 hash 不变 | 否 |
| 兼容回归 | 原有 catalog/validate/run/instantiate 行为不变 | 否 |

---

## 8. 交付边界

- 本次产出：**本文档** + ADR-A 状态确认为 PROPOSED + `REPAIR-34B = NEEDS_APPROVAL`
- 未产出：迁移文件、模型变更、API、表、任何数据
- 实施启动条件：明确授权"允许新增 144032 迁移并建四表，但不开放 Phase 10.4 执行"
