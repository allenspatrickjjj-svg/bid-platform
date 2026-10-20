# WAVE2 API 设计文档 — TASK-V1.4.0-WAVE2-ARCHITECTURE-001-R1

> **文档编号**：WAVE2-API-001
> **配套文档**：WAVE2-PRD.md → WAVE2-ARCHITECTURE.md → WAVE2-DATA-MODEL.md → **本文** → WAVE2-AI-GATEWAY-MCP-DESIGN.md / WAVE2-DEVELOPMENT-ROADMAP.md
> **基线**：WAVE1 = v1.2.0 SEALED，HEAD = `cf7f49f9953b7b61af1b03a1d042a15e83e7cc27`
> **文档性质**：DESIGN ONLY。禁 implementation / commit / push / tag / deployment。唯一允许写入：`docs/wave2/`。

---

## 0. 铁律（前置）

| # | 铁律 | API 落点 |
|---|------|----------|
| R1 | TENANT ISOLATION | 每个业务端点服务端解析 tenant（`resolve_tenant_for_user`）；客户端 tenant_id 仅选择项 |
| R2 | RBAC FAIL-CLOSED | 权限校验 TenantUser 主键；失败 403/404，绝不放行 |
| R3 | CANONICAL AUTHORITY | 项目解析经 `require_biz_project`；跨租户/不存在 404 |
| R4 | AI GATEWAY | AI 端点只返回 Recommendation；provider/model 不暴露给客户端选择 |
| R5 | MCP BOUNDARY | 外部智能体只经 MCP 工具面；禁为外部开内部 HTTP 端点 |
| R6 | HUMAN GATE | 写操作确认入口强制；AI 建议 ≠ 正式结果 |
| R7 | NO FAKE SUCCESS | API 响应含真实状态；禁伪造成功 |
| R8 | SECRETS | 响应禁含密钥 / 完整 prompt |
| R9 | AUTHORIZATION | 新端点须报批 |
| R10 | WRITE SCOPE | 本文纯设计 |

---

## 1. API 设计原则

1. **服务端权威**：租户 / 项目 / 权限一律服务端解析；客户端身份字段（tenant_id / project_id / actor）仅作选择项或路由参数。
2. **Fail-Closed**：解析失败 = 拒绝；跨租户 = 404（不泄露存在性）；能力未配置 = 诚实 UNAVAILABLE。
3. **最小暴露**：响应只含 scope 内数据；知识上下文只返回 `allowed_document_ids`。
4. **幂等**：写端点支持幂等键（外部 attempt / AIJob 模式）。
5. **契约稳定**：WAVE1 已封版端点（V11 canonical / Commander 3 API）签名不变；WAVE2 只追加。
6. **类型化契约**：后端 Pydantic + 前端 `api.d.ts` / `commanderContract.ts` 双向约束（Phase 65/66 成果）。

---

## 2. 现有 API 面盘点（WAVE1 实测）

### 2.1 Canonical V11（`/api/v11`，10 端点 — 全部服务端租户+项目解析）

| 方法 | 路径 | 用途 | 租户/项目解析 |
|------|------|------|---------------|
| GET | `/projects/{project_id}/artifacts` | 文档工件列表 | `_tenant` + `_project` |
| POST | `/projects/{project_id}/artifacts` | 创建工件 | 同上 |
| POST | `/projects/{project_id}/decision` | 投标决策 | 同上 |
| GET | `/projects/{project_id}/decision` | 决策查询 | 同上 |
| POST | `/projects/{project_id}/submit` | 提交 | 同上 |
| GET | `/projects/{project_id}/snapshots` | 快照列表 | 同上 |
| POST | `/projects/{project_id}/result` | 结果 | 同上 |
| GET | `/projects/{project_id}/results` | 结果列表（BLOCKER-1 修复消费点） | 同上 |
| POST | `/projects/{project_id}/quote-snapshots` | 报价快照创建 | 同上 |
| GET | `/projects/{project_id}/quote-snapshots` | 报价快照查询 | 同上 |

**解析范式（情况 A — 正确契约）**：
```python
def _tenant(db, user, requested):
    return resolve_tenant_for_user(db, user.id, requested)   # 会话推导；requested 仅选择项
def _project(db, tenant_id, project_id):
    return require_biz_project(db, tenant_id, project_id)    # 跨租户/不存在 404 fail-closed
```

### 2.2 外部派发（External Dispatch，8 端点）

| 方法 | 路径 | 用途 |
|------|------|------|
| POST | `/api/external-dispatch`（create） | 创建派发单 |
| GET | `/api/external-dispatch`（list） | 派发列表 |
| POST | `/api/external-dispatch/{dispatch_id}/claim` | 领取（human executor 拒绝） |
| POST | `/api/external-dispatch/attempts/{attempt_id}/heartbeat` | 租约保活 |
| POST | `/api/external-dispatch/attempts/{attempt_id}/submit` | 提交 Recommendation |
| POST | `/api/external-dispatch/attempts/{attempt_id}/process` | 处理提交 |
| POST | `/api/external-dispatch/attempts/{attempt_id}/deposit-knowledge` | 知识入库 |
| POST | `/api/external-dispatch/attempts/{attempt_id}/retry` | 重试 |

### 2.3 知识飞轮（Flywheel）
- POST `/api/tenants/{tenant_id}/flywheel/run`
- POST `/api/tenants/{tenant_id}/tenders/{tender_id}/deposit-knowledge`
- POST `/api/tenants/{tenant_id}/solutions/{solution_id}/final/deposit-knowledge`
- GET `/api/tenants/{tenant_id}/knowledge/bases`
- GET `/api/tenants/{tenant_id}/knowledge/bases/{kb_id}/documents`

### 2.4 Commander（严格 3 API — frozen）
- WAVE1 frozen contract：Commander API 数 = 3，禁第 14 个 Commander 命令。
- canonical 路由 = `/projects/:projectId/commander`（动态 projectId，禁硬编码 /project/1）。

### 2.5 其他业务面
analysis / scorestrategy / pricing / commercial / capability / knowledge / selection / bidops / biddoc / workflow / agents / business_ai / governance / rbac / identity_binding / ops / stats / traces / home / platform / search / workspace / jobs / tenant / users / auth / ai 等路由（WAVE1 已上线，WAVE2 默认不改签名）。

### 2.6 MCP 工具面（非 HTTP REST，经 `mcp_transport`）
get_task_package / get_project_context / get_score_items / get_strategy / get_products / get_indicators / get_knowledge_context / submit_result / update_job_status / get_executor_contract（+ 执行器生命周期工具，详见 WAVE2-AI-GATEWAY-MCP-DESIGN.md）。

---

## 3. 通用契约（所有端点强制）

### 3.1 请求契约
- 认证：`require_password_current`（HTTP 会话）或 MCP auth_provider（外部）。
- 租户：客户端 `tenant_id` 仅选择项；服务端 `resolve_tenant_for_user(db, user.id, requested)` 推导。
- 项目：路径 `project_id` 经 `require_biz_project` 校验（canonical BizProject 权威）。
- 权限：`has_permission(db, tenant_id, tenant_user_id, code)`（TenantUser 主键）。

### 3.2 响应契约
| 场景 | 状态码 | 语义 |
|------|--------|------|
| 成功 | 200 | 真实数据 |
| 未认证 | 401 | |
| 无权限 | 403 | |
| 跨租户 / 不存在 | 404 | 不泄露存在性 |
| 租户 scoped 会话 Core 写被拒 | 404（钩子映射） | 排障注意：极易误判为「不存在」 |
| legacy 写被 cutover 拦截 | 409 LEGACY_WRITE_DISABLED | 可逆 |
| 能力未配置 | 200 + status=UNAVAILABLE 或 503 | 诚实降级，禁伪造成功 |
| 服务端错误 | 500 | 禁泄露内部细节 |

### 3.3 序列化
- `serialize(x)` 统一序列化（database 模块）。
- 时间字段为字符串（`"%Y-%m-%d %H:%M"`），WAVE2 保持不改为 datetime 类型（避免破坏前端契约）。

---

## 4. WAVE2 新增 API 设计（候选 — 均须报批）

> **默认原则**：WAVE2 优先不新增 HTTP 端点；能力状态 / 通道状态 / 验收证据尽量经既有端点 + 配置查询面暴露。以下为候选。

### 4.1 候选 API-1：能力状态查询（AI Capability Status）— PENDING

```
GET /api/ai/capabilities
Response: [{ "capability": "analysis.suggest",
             "status": "CONFIGURED" | "FAIL_CLOSED" | "DEGRADED" | "UNAVAILABLE",
             "provider_id": "starsea", "model_id": "deepseek-v4-flash",
             "channel": "starsea" | "volcark",
             "fail_closed_reason": null | "api_key_not_injected" | ... }]
```
- 用途：US-B1 / US-E1（诚实状态）；前端空态面板消费。
- 约束：禁暴露密钥；禁返回 prompt。
- **默认推荐：批准**（这是「不伪造 ready」的 API 基础设施）。

### 4.2 候选 API-2：通道健康（Provider Channel Health）— PENDING

```
GET /api/ai/channels
Response: [{ "channel": "starsea", "enabled": true, "last_outcome": "success"|"fail"|"unknown",
             "last_checked_at": "...", "detail": "..." }]
```
- 用途：ADR-W2-003 双通道可观测；运维验收。
- **默认推荐：批准**（轻量，只读）。

### 4.3 候选 API-3：外部 attempt 审计查询 — PENDING

```
GET /api/external-dispatch/{dispatch_id}/attempts
Response: [{ attempt_no, status, executor, lease_expires_at, heartbeat_at,
             submission_digest, failure, created_at, updated_at }]
```
- 用途：US-A3 / RG-03 机械证据（attempt 状态机全历史）。
- **默认推荐：批准**（验收硬需求；只读）。

### 4.4 候选 API-4：执行器注册管理 — PENDING

```
POST /api/external-executors        （注册：executor_key / tool_scope / lease_ttl）
GET  /api/external-executors        （列表）
POST /api/external-executors/{id}/suspend
POST /api/external-executors/{id}/revoke
```
- 用途：US-A1。
- **默认推荐：不批准（WAVE2-R2 先配置化注册）；真实验收需要再报批**（与 DATA-MODEL C-1 联动）。

### 4.5 明确不新增（NON-GOALS）
- 不为外部智能体开内部业务 HTTP 端点（R5：只经 MCP）。
- 不新增 Commander API（严格 3 个 frozen）。
- 不新增 Public API（除非显式授权）。
- 不改 V11 / external-dispatch / flywheel 既有签名（只追加）。

---

## 5. MCP 工具面与 HTTP API 的边界

| 维度 | HTTP API（前端消费） | MCP 工具（外部执行器消费） |
|------|----------------------|---------------------------|
| 认证 | 会话（require_password_current） | auth_provider（凭证→身份） |
| 租户 | 会话推导 | 凭证推导（fail-closed） |
| 数据范围 | 用户可见范围 | **任务 scope 内**（get_task_package 授权范围） |
| 写语义 | 完整业务写 | submit_result = Recommendation；update_job_status = 状态机 |
| 知识 | 按权限 | 最小权限（allowed_document_ids） |
| 人工门禁 | UI 强制 | 服务端强制（Recommendation ≠ Final） |

**边界规则**：MCP 工具禁代理任意 HTTP 端点；每个工具 = 一个受控能力，schema 显式声明。

---

## 6. 版本化与兼容性

| 规则 | 说明 |
|------|------|
| V1 | 既有端点（v11 / external-dispatch / flywheel / commander）签名冻结，WAVE2 不改 |
| V2 | 新端点只追加，不重命名、不删字段、不改类型 |
| V3 | 破坏性变更 = 新版本前缀（如 /api/v12），旧版并行保留一个波次 |
| V4 | 前端 api.d.ts 与后端契约同步更新（Phase 65/66 机制） |
| V5 | MCP 工具 schema 变更须 capability negotiation 兼容（listChanged=False 保持） |

---

## 7. 验收标准（API 面）

| # | 验收项 | 证据 |
|---|--------|------|
| 1 | V11 10 端点契约不回归 | 既有测试 + 静态门禁 |
| 2 | 跨租户访问 404 | E2E / 集成测试 |
| 3 | 能力状态诚实（fail-closed 可见） | API-1 响应测试 |
| 4 | 双通道可查询 | API-2 响应测试 |
| 5 | attempt 全历史可查 | API-3 响应测试 |
| 6 | MCP 工具 schema 稳定 | tools/list 快照对比 |
| 7 | 新端点全部报批后实现 | commit 级 scope 审计 |

---

## 8. 已明确 vs 待定

### 8.1 已明确（CONFIRMED）
- 现有 API 面盘点（§2）：V11×10、external-dispatch×8、flywheel×5、commander×3、MCP 工具 10+。
- 通用契约（§3）：服务端租户解析 + 404 fail-closed + 409 cutover。
- MCP/HTTP 边界（§5）。

### 8.2 待定（PENDING）+ 默认推荐
| # | 待定项 | 默认推荐 | 关联 |
|---|--------|----------|------|
| P1 | API-1 能力状态查询 | 批准 | §4.1 |
| P2 | API-2 通道健康 | 批准 | §4.2 |
| P3 | API-3 attempt 审计查询 | 批准 | §4.3 |
| P4 | API-4 执行器注册管理 | R2 先不批准；配置化注册先行 | §4.4 / DATA C-1 |
| P5 | 是否引入 /api/v12 | 不引入（无破坏性变更需求） | §6 |

---

## 9. HARD STOP

- 本文档不授权实现任何端点。候选 API-1..4 = PROPOSED。
- 下一步（批准候选 / 调整契约 / 开启 R2 API 实施）= Architecture Controller 决策。

**WAVE2_API_DESIGN_STATUS = DRAFTED（pending Architecture Controller review）**
