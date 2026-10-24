# Phase 44 — 审计清偿 Wave C（租户 / 组织 / 资源归属 + 治理域）

> 承接 `docs/phase-43-audit-coverage-wave-b-spec.md` §6 的 Wave C 建议。
> 范围：`tenant.py` 9 个写端点 + `governance.py` 8 个写端点。
> 结论：**17/17 处置完毕**，但按语义分成四类，不是一律写 `AuditLog`。

## 1. 为什么不能「一律写 AuditLog」

本批遇到两个**结构性约束**，若强行统一写 AuditLog 会产生假留痕：

1. **租户删除**：`AuditLog.tenant_id` 是 `NOT NULL` 外键。租户 `delete_tenant`
   是硬删除（cascade），先写 AuditLog 再删租户 → 审计行被级联清掉，等于没记；
   若反过来（删后写）则 `record_audit` 的 `get_tenant()` 直接 404。
   → 只有**允许 tenant_id 为空**的 `GovernanceEvent` 能存活。
2. **治理域本就有权威审计表**：`GovernanceEvent`（append-only，含
   `actor_user_id / action / reason / target_id`），并由
   `GET /api/governance/tenants/{tid}/audit` 暴露。再写一份 AuditLog 会造成
   「同一动作两条记录」的重复记账。

因此本批按四类分流。

## 2. 四类处置

### 2.1 路由层 AuditLog（4 处）

| 端点 | entity_type | action | detail 内容 |
| --- | --- | --- | --- |
| `POST /api/tenants` | `tenant` | `create` | `code=...` |
| `PATCH /api/tenants/{id}` | `tenant` | `update` | **仅变更字段名**（name/description/status），不记内容 |
| `POST /api/tenants/{id}/organizations` | `organization` | `create` | `code=...` |
| `POST /api/tenants/{id}/resources` | `tenant_resource` | `attach` | `project:42` 形式（类型:资源 id） |

> `attach_resource_api` 原本没有会话用户（只有一个 body），补
> `actor=Depends(require_password_current)`——**只加依赖，不改请求契约**，
> 使 `user_id` 可追溯。

### 2.2 平台级治理事件（1 处，存活级联）

`DELETE /api/tenants/{id}`：

1. 先 `get_tenant()` 校验存在；
2. 写 `GovernanceEvent(action="tenant.deleted", tenant_id=NULL, target_id=<被删租户>)`，
   `reason="平台管理员删除租户"`；
3. `db.commit()` 后执行硬删除。

**新增只读端点**：`GET /api/governance/system/audit?limit=N`（仅平台治理主体
`is_platform_admin`）。此前只有**租户维度**的 audit 读端点，平台级事件
（`tenant_id IS NULL`，如 system.bootstrap、tenant.deleted）**无处可查**，
等于「写了但看不到」。响应含 `scope: system|tenant`。

### 2.3 服务层治理事件（10 处，链路证明）

`governance.py` 的 8 条路由 + `tenant.py` 的 `create_tu_api` / `add_membership_api`
都转发到 `governance.py` 服务函数，服务内 `_event()` 写 `GovernanceEvent`：

| 路由 | 服务函数 | action |
| --- | --- | --- |
| `system_bootstrap` | `bootstrap_system_admin` | `system.bootstrap` |
| `orphan_governor` | `bootstrap_orphan_governor` | `tenant.orphan_bootstrap` |
| `add_member` | `add_existing_user` | `tenant.member_added` |
| `remove_member` | `remove_existing_user` | `tenant.member_removed` |
| `provision_principal` / `create_tu_api` | `provision_tenant_user` | `tenant.principal_provisioned` |
| `create_role` | `create_tenant_role` | `tenant.role_created` |
| `assign_permission` | `grant_role_permission` | `tenant.role_permission_granted` |
| `assign_role` / `add_membership_api` | `grant_tenant_role` | `tenant.role_granted` |

守卫对每条做**三段断言**：路由存在 → 路由体确实调用该服务函数 → 服务函数体内
确有该 action 字面量的 `_event` 调用。

### 2.4 恒 403 端点（2 处，非写）

`DELETE /api/organizations/{id}`、`DELETE /api/memberships/{id}` 首条语句即
`raise HTTPException(403, "…需专用治理流程")`，其后为死代码。它们**不产生任何写入**，
故不需要审计，但必须防止「某天被放开成写通道却不带审计」：

新守卫 `ALWAYS_FORBIDDEN` 断言 ① 首条语句是 `raise`；② 函数体内无
`db.add/commit/delete/flush`。一旦有人改成真删除，测试直接红并强制补审计。

## 3. 守卫强化（本轮顺带修的判据缺陷）

- `AUDIT_MARKERS` 增加 `_event` / `_platform_event`：承认治理域事件表的审计地位
  （否则治理域会被误判为零审计）。
- `DB_WRITE_MARKERS` 由 `'delete'` 改为 `id='delete'`：原判据会把装饰器
  `@router.delete(...)` 的 `attr='delete'` 误判为「函数体内有数据库写操作」，
  导致恒 403 端点假阳性失败。这是判据 bug，不是被测代码问题。

## 4. 数字（口径）

| 指标 | 数值 |
| --- | --- |
| 写端点总数 | 219 |
| 路由层已留痕 | 132（Wave B 的 128 + 本批 4） |
| 路由层未留痕 | 87 |
| 其中：服务层已审计（链路证明） | 28（Wave B 18 + Wave C 10） |
| 其中：治理事件留痕（租户删除） | 1 |
| 其中：恒 403 非写 | 2 |
| 其中：只读豁免 | 1 |
| **真实缺口** | **55** |

## 5. 剩余真实缺口 55（Wave D 候选）

| 模块 | 数量 | 备注 |
| --- | --- | --- |
| `auth.py` | 7 | 会话/用户管理 → **必须脱敏**（不记密码/令牌，只记「已变更/已撤销」） |
| `ai.py` | 6 | AI 配置写 → **api_key 只记「已变更」**，绝不记值 |
| `workflow.py` | 5 | 流程编排 |
| `knowledge` 系（knowledge / api_bid_knowledge / knowledge_flywheel / knowledge_quality） | 7 | 知识入库/质量/飞轮 |
| `agent_execution.py` / `agents.py` | 6 | Agent 执行与确认 |
| `governance.py`/`tenant.py` 剩余 | 0 | 本批已清零 |
| 其余（`flywheel` / `capability` / `canonical` / `business_ai` / `platform` / `mcp` / `ops` / `identity_binding` / `rbac` / `bid_commander` / `bid_knowledge_center` / `biddoc` / `proposal_generation` 服务层等） | 24 | 部分为平台/内部运维面 → **先判定是否纳入业务审计**，不盲目补 |

建议 Wave D：`auth` + `ai`（先定脱敏规则，再补）→ `workflow` + 知识系 → 其余按「是否
业务可感知」逐模块裁决。

## 6. 门禁

- 新增 `tests/test_phase44_tenant_governance_audit.py`（11 例）：
  创建/更新留痕且 detail 不记内容；删除后证据存活且 `/system/audit` 可查
  （`scope=system`）；非平台主体 403；组织与资源归属留痕；恒 403 端点零写入；
  principal/role 事件留痕且**不含口令**。
- 回归：`test_tenant.py` / `test_governance_security.py` /
  `test_security_tenant_auth.py` / `test_phase42_audit_coverage.py` 全绿。
- 后端全量回归：**2776 例 collected，无失败**（17m25s；首轮曾暴露
  `test_test_isolation` 的变量名冲突，改名 `tmp_engine` 后清零）。
- CI（push `7116590`）：run **40099662370** 六 job 全 success
  （classify / docs-gate / test / test-postgres / frontend-test / **browser-e2e**）；
  docker-build run **40099662366** success。
- 前端未改动。
