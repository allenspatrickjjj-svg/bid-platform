# WAVE2 Phase C-5 Architecture Plan
## AI Agent + Context + MCP Ecosystem

---

## 1. C-5 Goal Definition

### Core Objective
Extend Phase C-4 integrated Agent + Context + MCP platform to become a self-optimizing, multi-provider AI ecosystem with autonomous capabilities, tool marketplace, and enhanced collaboration features — **without** bypassing any existing security boundaries.

### Key Goals
1. **Agent Autonomy**: Add intelligent planning, task decomposition, and execution graph capabilities (constrained by Human Gate)
2. **MCP Ecosystem**: Build tool registry, versioning, permissioning, and audit capabilities
3. **AI Collaboration**: Enable multi-provider routing, fallbacks, cost control, and token budget management
4. **Context Intelligence**: Add context ranking, caching, and versioning for performance
5. **Human + AI Collaboration**: Integrate with WorkBuddy Desktop for hybrid collaboration

### Hard Constraints (Must Maintain)
- ✅ **Tenant Isolation**: All operations strictly bound to tenant_id
- ✅ **RBAC fail closed**: Permission checks must always deny on error
- ✅ **Canonical Authority**: All business data access read-only
- ✅ **AI Gateway Boundary**: No direct Provider calls (must route via AI Gateway)
- ✅ **MCP Boundary**: Agent cannot call Tools directly (must use MCP Runtime)
- ✅ **Human Apply**: All AI outputs require manual review (no automatic write to business data)

---

## 2. Existing Capacity Reuse Boundary

### Reusable Components (C-4)
| Component | Status | Usage Scope |
|-----------|--------|-------------|
| AgentExecutor | ✅ Complete | Full lifecycle, state machine, Human Gate enforcement |
| ContextBuilder | ✅ Complete | Project context aggregation, read-only |
| ToolExecutor | ✅ Complete | MCP Tool execution, auth, logging |
| ToolRegistry | ✅ Complete | Tool CRUD, tenant isolation, enabling/disabling |
| HumanGate | ✅ Complete | AI_GENERATED marking, WAITING_HUMAN state |
| AgentExecution API | ✅ Complete | All endpoints + security checks |
| Context API | ✅ Complete | Project context builder |
| MCP Runtime | ✅ Complete | Execution, auth, logging |
| AI Gateway | ✅ Complete | Provider abstraction, no direct calls |
| Tenant Isolation | ✅ Complete | All queries filter by tenant_id |

### Boundary Constraints
- **No modification**: Phase C-4 components are complete (will not be modified in C-5)
- **No bypass**: All existing security boundaries must remain intact
- **No additional tables forbidden**: Database schema can be extended only for new C-5 features
- **No Human Gate relaxation**: All new AI outputs must still go through manual review

---

## 3. New Capability Design

### 3.1 Agent Runtime Evolution (C-5 Enhancements)

#### Planner: Intelligent Task Decomposition
- **Status**: ADR Candidate (Requires no code change, adds planner module)
- **Design**:
  - Add `TaskPlanner` module with LLM-based step decomposition
  - Plan validation: Ensure steps form a DAG (Directed Acyclic Graph)
  - State machine extended to support PLANNING → DECOMPOSING → RUNNING
  - Constraints: Must still use existing AgentExecutor state machine
  - Must not bypass Human Gate
- **Security**: Planner runs in read-only mode, no data modification

#### Task Execution Graph
- **Design**: Replace linear step list with execution graph
  - Nodes: Execution steps (tool calls, aggregations)
  - Edges: Dependencies between steps
  - Parallel execution where possible (still constrained by Human Gate)
- **Database Impact**: Extend `agent_execution_steps` with `depends_on` and `order` columns
- **API Impact**: Add `/api/agent/graph` endpoint for execution visualization

#### Agent Self-Optimization
- **Design**: Add performance tracking and tool selection optimization
  - Track success rates of tools per Agent/capability
  - Auto-adjust tool selection based on historical performance
  - Add retry policy per tool (configurable)
- **Security**: Optimization data is read-only for end-users

### 3.2 MCP Tool Ecosystem Extension

#### Tool Marketplace
- **Design**: Centralized tool registry with public/private tools
  - Public tools: Shared across tenants (with RBAC)
  - Private tools: Tenant-specific
  - Tool discovery endpoint: `/api/mcp/marketplace`
- **Versioning**: Add semantic versioning to MCPTool table
  - New table: `mcp_tool_versions` (version, changelog, deprecated flag)
- **Audit**: Extend `mcp_executions` with audit fields
  - New columns: `tool_version`, `execution_duration`, `token_count`, `success`
- **Permission Fine-Graining**: Per-tool permissions per tenant

#### Tool Dependency Graph
- **Design**: Tools can declare dependencies on other tools
  - Enforce dependency ordering during execution
  - Prevent circular dependencies
  - Enable tool composition for complex workflows
- **D-10 修正注（2026-10-30）**：C-5.2 分片按裁决落地**声明 + 循环预防 +
  执行时传递闭包可用性门禁（fail closed）+ 拓扑排序计划面**——迁移
  143002 新表 `mcp_tool_dependencies` + Registry 依赖图服务 + Router
  五端点（dependencies GET/POST/DELETE + closure + topological）；
  "Enable tool composition"（多工具编排执行）属独立能力域，**留待后续
  分片**（防范围蔓延），授权时另行记录。计划 §10 新表清单相应增补
  `mcp_tool_dependencies`。
- **D-11 修正注（2026-10-31）**：C-5.3 分片按裁决落地 **Tool Composition
  Execution**（docs/authorization-decisions-v1.2.md D-11 六项 scope）——
  显式步骤列表经 `ToolExecutor.execute_tool` 全门禁链顺序执行（不新建
  执行路径、不引入写能力）；顺序须为声明依赖图的线性扩展（直接边校验
  即完备判定，违则 409 零执行）；`{"$ref": "<tool>.<点分路径>"}` 结果
  传递（dict 键 + 列表下标段，不可解析 → 该步失败并中止）；首败中止 +
  per-step execution_id 确定性派生（`{comp_id}:{i}:{tool_name}`）幂等
  重放（失败编排终态不复活；execution_id 复用形态不同 → 409）；**不建
  新表**（per-step `mcp_executions` 行为 canonical 审计，延续 D-09
  「禁并行审计表」裁决，comp id 前缀关联）。

### 3.3 AI Gateway Runtime Enhancement

#### Multi-Provider Routing
- **Design**: Smart routing between configured providers (starsea, volcark, etc.)
  - Load balancing across providers
  - Fallback to secondary provider on failure
  - Cost-based routing (cheapest first, within budget)
- **Database Impact**: No schema change (config stored in existing `ai_model_configs`)
- **API Impact**: Add `/api/ai/providers` endpoint for status and routing
- **D-13 修正注（2026-10-31）**：C-5.5 分片按裁决落地 **Multi-Provider
  Routing**（docs/authorization-decisions-v1.2.md D-13 八项 scope）——
  ① `backend/ai_infra/routing_profile.py`：`RoutingProfile`（task_type →
  有序候选链，primary 在前 fallback 依序；构造期结构校验 fail-closed：
  空键/空链/非二元组/空元素/链内重复；`chains` MappingProxyType 只读；
  键取 ai_infra task_type 命名空间，与 routing.json 的 capability 键
  跨命名空间映射禁按名猜）；② `ProviderError` 显式 `retryable` 分类
  （回退判定唯一依据，禁消息猜测）；③ `ModelRouter.candidates()` 链
  决策树（链保序 + `strategy` 标识；未注册/停用/能力不匹配候选逐个
  剔除；全无效 → RoutingError fail-closed；无链 task_type 维持静态
  单目标，Phase 4 错误消息逐字保持）；④ `AIGateway.execute()` 有界
  failover 循环（retryable 失败/实例缺失 → 推进下一候选；非 retryable
  → fail fast 原错上抛；全链耗尽 → 末位异常；禁双计——记账仅最终
  成功 attempt；预算闸循环前一次；幂等 success 早返回先于一切路由）；
  ⑤ **「No schema change」计划表述修正**：迁移 **144002** 为
  `ai_executions` additive 补列 `failover_trail`（Text，NULL=无回退；
  回退轨迹 JSON 序列化落库，与响应 `metadata["failover_attempts"]`
  同源；表数 132 不变）；⑥ `GET /api/ai/routing` 只读端点（无鉴权，
  拓扑：supported_task_types / static_routes / 每任务 strategy+有效
  候选序列；全无效链以 `strategy="unavailable"`+error 如实呈现），
  并修正 `/api/ai/providers` 返 `_GATEWAY` 单例真实注册表（原每次
  新建 `build_default_registry()`，与单例 diverged）。**暂缓项**
  （D-13 ⑥，不虚构接通）：负载均衡 / 成本排序路由 / 每租户配置表 +
  `POST /api/ai/routing/config` / degraded 自动降级 / 真实 provider
  链生产迁入。

#### Cost Control & Token Budget
- **Design**: Per-execution token tracking and budget enforcement
  - `ai_executions` table extended with `token_count`, `estimated_cost`
  - Global tenant budget limit
  - Block execution if budget exceeded
- **Audit**: Token usage tracking complete with `TokenUsage` table (already exists in Phase B)
- **D-12 修正注（2026-10-31）**：C-5.4 分片按裁决落地 **Tenant Token
  Budget**（docs/authorization-decisions-v1.2.md D-12 八项 scope）——
  新表 `ai_tenant_budgets`（迁移 **144001**，tenant_id UNIQUE、
  monthly_token_limit nullable=无限制、enabled 停用开关；业务表
  131 → 132）+ `ai_executions` 补列 `total_tokens`（同迁移，修复
  Phase B 存量缺陷：services.py L115/L209 意图引用但列不存在，
  GET /api/ai/executions 恒 500 且零测试覆盖）；服务
  `ai_infra/budget.py`（日历月窗口、本地时间基准、now 可注入、
  全状态计 token 保守口径；三分强制语义：未配置/停用/显式无限制
  → 不强制，enabled+limit → used≥limit 阻断）；`AIGateway.execute()`
  预算闸（幂等早返回后、start_execution 后、provider 前；仅 db
  模式强制；阻断经 fail_execution 落库 error_code=
  BudgetExceededError；检查自身异常 fail closed）；端点
  `GET/PUT /api/ai/budget`（租户经 canonical require_legacy_tenant，
  **不采用**本计划 §6/§11 的 `/api/ai/budget/{tenant_id}` 路径参数
  形态——路径传租户违背 CTL-2；**删除**计划中
  `POST /api/ai/budget/reset`——用量由 ai_executions 聚合派生，
  reset 需删执行历史 = 毁审计，窗口随日历月自然滚动）；RBAC 新增
  `ai.budget.manage`（SYSTEM + BIZ_ADMIN）并附带修复 `mcp.read`
  补入 BIZ_ADMIN（C-5.1 起运行态缺口）。**生产边界**：生产 AI
  调用仍走 legacy `llm.py`，预算闸位于 gateway choke point；把
  真实调用迁入 gateway 属 TASK-002+ 范围，另行授权，不虚构接通。

### 3.4 Context Intelligence Enhancement

#### Context Ranking & Prioritization
- **Design**: Context builder ranks relevance of data for current Agent capability
  - New `context_relevance` field in context snapshot
  - Filter data based on Agent's requested capabilities
  - Optimize context size (reduce token usage)
- **API Impact**: Context endpoints add `include_relevance` query parameter

#### Context Cache
- **Design**: Read-only context caching for repeated requests
  - New table: `context_cache` (tenant_id, project_id, context_hash, cached_data)
  - TTL-based invalidation
  - Reuse existing `input_context_hash` in AgentTask for cache key
- **Security**: Cache is tenant-isolated, cannot cross-tenant

#### Context Versioning
- **Design**: Track historical context snapshots
  - Extend `agent_context_snapshots` with version, previous_hash
  - Full history for compliance and debugging
  - Time-travel query for context at point in execution
- **D-14 修正注（2026-10-31）**：C-5.6 分片按裁决落地 **Context
  Intelligence 补完**（docs/authorization-decisions-v1.2.md D-14 六项
  scope + Ranking 暂缓，已封 `4de7b41`）——① **孤儿 router
  repair-and-mount**（镜像 D-09/C-5.1 先例）：四端点 `LegacyUserMembership
  .first()` 无排序租户推导（D-06 同型）改 canonical `require_legacy_tenant`，
  挂载入 main.py `PROTECTED`；顺带修复 Phase C-3 遗留断裂
  （`snapshot.py _get_model()` 绝对导入 ImportError → `/snapshots` 端点恒
  500，孤儿从未执行故未暴露）；② 新表 `context_cache`（迁移 **144003**，
  **加表：业务表数 132 → 133**；`UNIQUE(tenant_id, project_id,
  context_hash)` + 租户/项目/过期三索引；幂等范式镜像 900001/144001）；
  ③ Cache 服务 `context_intelligence/cache.py`（get/get_latest/put/
  invalidate_project；tenant 构造注入强制；TTL 默认 3600s；**过期 = 读时
  过滤不 purge**——清理走显式 invalidate，禁定时 purge）；④ Snapshot
  Versioning additive（同迁移给 `agent_context_snapshots` 加 `version`/
  `previous_hash` 两 nullable 列，存量行 NULL；`create_versioned_snapshot`
  / `get_version_chain`；**存量 `create_snapshot` 同 execution 幂等拒绝
  语义不改**）；⑤ 三新端点（`GET /api/context/cache/{project_id}` 诚实
  空态 hit=false 200 / `POST /api/context/cache/invalidate` 写端点需
  `context.cache.manage` / `GET /api/context/history/{execution_id}`
  版本链只读投影）。**Ranking 暂缓**（D-14 ⑥）：五步算法要求的客观信号源
  （用户反馈/历史采纳/人工评分）全仓为零，无信号源排名 = 虚构智能
  （D-03 约束 ①），数据基础就绪后再裁。**新待裁项（D-15 候选）**：
  `context_cache`/`agent_context_snapshots` 的 `project_id` FK→legacy
  `projects.id`，canonical 租户（`biz_projects`）无 legacy projects 行 →
  写路径生产不可达（local-prod 实证：PG 强制 FK 拒绝 insert）；当前零生产
  写侧调用方故不阻塞，resolver→cache 接线时先裁坐标靶。

### 3.5 Human Gate Evolution (No Relaxation)

#### Batch Approval/Rejection
- **Design**: Allow bulk approval/rejection for executions
  - New endpoint: `/api/agent/executions/batch/approve`
  - New endpoint: `/api/agent/executions/batch/reject`
  - Still requires explicit approval for each execution
- **Security**: Still enforces `requires_human_review = True` for all AI outputs

#### Approval Workflow
- **Design**: Add approval workflow with role-based steps
  - Tenant admin approver + user roles
  - Audit trail with multiple approvals
  - Still no automatic data modification
- **D-16 修正注（2026-10-31）**：C-5.7 分片按裁决落地 **Human Gate
  Evolution 批处理能力**（docs/authorization-decisions-v1.2.md D-16 三项
  scope + 一项暂缓，已封 `f48e2d5`）——① 批处理审批端点
  `POST /api/agent/executions/batch/approve` / `.../batch/reject`：
  结构校验 400（空 / 重复 / 超 `MAX_BATCH=50` / 非法 id）+ 预校验 fail
  closed 零副作用（不存在 404 / 非 `WAITING_HUMAN` 409 携 `blocked`
  清单）+ 逐条走 `HumanGate` 原生路径 + **每条一条审计**（禁批量汇总
  审计）+ 执行期并发失败如实 `partial=true`；**批量 ≠ 免审**——
  `requires_human_review` 与状态机零变更；② 服务层
  `agent_runtime/batch_gate.py`（`BatchHumanGate` **组合**既有
  `HumanGate`，不改动 C-4 组件，承 §2「No modification」约束）；
  ③ 端点 additive 追加且须**前置**于 `/executions/{execution_id}/...`
  （int 路径参数会把 `batch` 吞成 422）。**Approval Workflow 暂缓**
  （D-16 ④）：本块要求的 `approval_workflows` 表 + steps/approvers/roles
  + `agent_tasks.approval_workflow_id` 在全仓零流程定义数据、零
  approver 角色配置、零前端入口、零需求载体——建流程引擎而无流程
  定义 = 虚构产品能力（同 D-14 Ranking 口径），数据基础就绪后另行裁决。
  **零迁移 / 零新表 / 零新权限点 / 零前端改动**（§10 新表清单与 §11
  端点块对本节的相应条目不生效）。

---

## 4. Agent Runtime Evolution (Phase C-5)

### Architecture Additions
```
User
↓
Agent Runtime (C-5 enhanced)
├─ TaskPlanner (intelligent decomposition)
├─ ExecutionGraph (parallel steps)
├─ SelfOptimizer (performance tracking)
↓
Context Intelligence (enhanced)
├─ ContextRanker (relevance filtering)
├─ ContextCache (read-only)
└─ ContextVersioner (history)
↓
MCP Runtime (extended)
├─ ToolMarketplace (registry + versioning)
├─ ToolAudit (execution logging)
└─ ToolDependencies (graph)
↓
AI Gateway (enhanced)
├─ MultiProviderRouter (load balance + fallback)
└─ BudgetController (cost control)
↓
Human Gate (enhanced)
└─ BatchApproval (bulk operations)
```

### Key Extensions to AgentExecutor
- Add `TaskPlanner` integration (already in C-4, needs enhancement)
- Add `ExecutionGraph` step execution instead of linear steps
- Add `SelfOptimizer` for tool selection
- Add `ContextRanker` context filtering
- Add `ToolAudit` integration for execution logging

---

## 5. MCP Tool Ecosystem Extension

### New Tables Required
| Table | Purpose | Migration Impact |
|-------|---------|-------------------|
| `mcp_tool_versions` | Tool version history | Add new table |
| `mcp_execution_audit` | Extended execution audit | ~~Add new table~~ **见下方 D-09 修正** |
| `context_cache` | Cached context snapshots | Add new table |
| `agent_execution_dependencies` | Execution step dependencies | Add new table |

> **D-09 修正（2026-10-30 Architecture Controller 裁决，docs/authorization-decisions-v1.2.md）**：
> 本表 `mcp_execution_audit`「Add new table」表述与 §10 L339「(extend existing MCPExecution)」
> 及 L90-91 加列口径自相矛盾。按 D-09 裁决，**不建并行审计表**（第二权威违 R3 canonical
> 收敛方向），改为 `mcp_executions` 加列扩展（`tool_version` / `token_count` / `success`，
> nullable additive；`execution_duration` 映射既有 `duration_ms`）。C-5.1 分片已按此实现
> （迁移 143001），本表该行以裁决为准。

### Tool Marketplace API
```
GET /api/mcp/marketplace
- Returns: List of all tools (public + tenant-specific)
Query params: capability, category, search

POST /api/mcp/tools/{tool_name}/versions
- Create new tool version (versioning)

GET /api/mcp/tools/{tool_name}/audit
- Execution history for a specific tool
```

### Tool Permission Model Enhanced
- Per-tool permission per tenant
- Tool version permissions can differ
- Tool dependency validation before execution
- **D-17 修正注（2026-10-31）**：C-5.8 分片按裁决落地 **Tool Version
  Permission 分级**（docs/authorization-decisions-v1.2.md D-17 五项 scope，
  已封 `c2f881b`）——① 迁移 **144004** 加列
  `mcp_tool_versions.permission_required`（String(100) nullable，**加列非
  加表 → 表数 133 不变**，存量 NULL = 继承，零行为变化）；②
  `effective_permission(tool, version) = version.permission_required or
  tool.permission_required`——版本级为空是**显式继承**（工具级 NOT NULL
  兜底，永不「缺失即放行」）；③ 登记期 **fail closed**：未知/空白/非字符串
  权限码一律拒绝（`UnknownPermissionError`）**且不留版本行**，路由 400
  （须先于 `ValueError → 409` 捕获）；④ 执行期按**本次将记录的版本**
  （`get_latest_version`，与 `_resolve_tool_version` 同坐标）取生效权限；
  ⑤ 端点 additive（`POST versions` 请求体可选字段 + `GET versions`
  逐版本权限与 `effective_permission` + marketplace
  `effective_permission`/`latest_version_permission`），零新权限点、零前端。
  **本节另两项已满足**：per-tool permission per tenant（工具行 tenant-scoped，
  Phase C-1）+ dependency validation before execution（C-5.2 传递闭包门禁）。
  **仍暂缓**：版本级权限的租户自助配置面（无前端需求载体）、版本级权限审计
  差异视图（需求未提出）。

---

## 6. AI Gateway Runtime Enhancement

### Multi-Provider Architecture
```
AI Gateway
├─ Provider Router
│  ├─ Provider A (starsea)
│  ├─ Provider B (volcark)
│  └─ Provider C (external)
├─ Fallback Logic
│  ├─ Try Provider A first
│  ├─ On failure → Provider B
│  └─ On failure → error
└─ Budget Controller
   ├─ Track token usage
   ├─ Compare against budget
   └─ Block if exceeded
```

### API Impact
```
GET /api/ai/providers
- Returns: All configured providers, current status, load

POST /api/ai/routing/config
- Update routing configuration per tenant

GET /api/ai/budget
- Get current budget usage

POST /api/ai/budget/reset
- Reset monthly budget
```
> **D-12 修正（2026-10-31，C-5.4）**：租户解析改 canonical
> `require_legacy_tenant`（X-Tenant-ID 头 + 活跃成员校验），落地形态为
> `GET /api/ai/budget` + `PUT /api/ai/budget`（租户不再走路径参数）；
> `POST /api/ai/budget/reset` **不实现**（用量由 `ai_executions` 聚合
> 派生，reset 需删执行历史 = 毁审计；月度窗口随日历月自然滚动，
> 限额变更走 PUT）。两点均需 `ai.budget.manage`。
>
> **D-13 修正（2026-10-31，C-5.5）**：Fallback Logic 落地为
> RoutingProfile 有序候选链 + Gateway 有界 failover 循环——仅
> `ProviderError(retryable=True)`（显式分类）或 provider 实例缺失
> 触发回退；非 retryable 失败 fail fast 原错上抛（禁静默替换）；
> 全链耗尽上抛末位异常；回退轨迹（trail）经迁移 **144002** 的
> `ai_executions.failover_trail` 列持久化（单 attempt 无回退时
> 列保持 NULL，零行为变化）。`POST /api/ai/routing/config`（每租户
> 路由配置写入）**暂缓**（D-13 ⑥）：路由链当前由代码注入
> （`ModelRouter(routing_profile=...)`），落地只读拓扑端点
> `GET /api/ai/routing` 供观测；每租户配置表 + 写入端点 +
> degraded 自动降级属后续授权范围。负载均衡与成本排序同样暂缓
> （计划 §3.3 明列的三项子能力仅落地「Fallback on failure」）。

---

## 7. Context Intelligence Enhancement

### Context Cache Strategy
- **Key**: `tenant_id:project_id:capability:context_hash`
- **Invalidation**: On project data change (via webhook from business service)
- **TTL**: 1 hour (configurable per tenant)
- **Security**: Tenant-isolated, no cross-tenant access

### Context Ranking Algorithm
1. Filter by requested Agent capabilities
2. Remove sensitive data (already done in C-4)
3. Rank relevance of each data point
4. Truncate to fit model context window
5. Return optimized context package

### API Impact
```
GET /api/context/cache/{project_id}
- Get cached context for project

POST /api/context/cache/invalidate
- Invalidate cache (on data change)

GET /api/context/history/{execution_id}
- Get context snapshot history for execution
```

---

## 8. Human Gate Evolution (No Changes to Core Rules)

### Batch Operations
```
POST /api/agent/executions/batch/approve
{
  "execution_ids": [1, 2, 3],
  "notes": "Batch approval for Q3 analysis"
}

POST /api/agent/executions/batch/reject
{
  "execution_ids": [4, 5],
  "reason": "Data incorrect",
  "execution_ids": [4, 5]
}
```

### Approval Workflow (Optional)
- Add `approval_workflow_id` to `agent_tasks` table
- New table: `approval_workflows` with steps, approvers, roles
- Still enforces `WAITING_HUMAN` → `APPROVED`/`REJECTED` state transitions

---

## 9. Security Model (Maintain All Phase C-4 Guarantees)

### No New Security Boundaries to Break
- All new features still enforce:
  - **Tenant Isolation**: All tables have `tenant_id`
  - **RBAC**: All API endpoints check permissions
  - **Canonical Authority**: All business data reads from canonical services
  - **AI Gateway**: All Provider calls still go through gateway
  - **MCP Boundary**: Agent cannot directly access Tools
  - **Human Gate**: All AI outputs still require manual review

### New Security Controls
- **Audit Logs**: Extended MCP execution audit tracks all tool usage
- **Budget Enforcement**: Prevents excessive spending per tenant
- **Tool Versioning**: Allows rolling back to previous tool versions
- **Cache Security**: Context cache is tenant-isolated

---

## 10. Database Impact Analysis

### New Tables Required
1. **mcp_tool_versions**: `id, mcp_tool_id, version, changelog, deprecated, created_at`
2. **mcp_tool_dependencies**: `id, tenant_id, mcp_tool_id, depends_on_tool_id, created_at` —— **D-10 落地（C-5.2，迁移 143002）**：工具级依赖边，同租户，UNIQUE(tenant_id, mcp_tool_id, depends_on_tool_id) 防重复，双 FK CASCADE；声明时禁环/自依赖，执行时传递闭包可用性门禁
3. **ai_tenant_budgets**: `id, tenant_id UNIQUE FK, monthly_token_limit nullable, enabled, created_at, updated_at` —— **D-12 落地（C-5.4，迁移 144001）**：租户月度 token 预算；nullable limit = 无限制；enabled = 停用开关；业务表数 131 → 132
4. **context_cache**: `id, tenant_id, project_id, context_hash, cached_data, created_at, expires_at` —— **D-14 落地（C-5.6，迁移 144003）**：`UNIQUE(tenant_id, project_id, context_hash)` 防重复（put upsert 同键刷新）+ 租户/项目/过期三索引；`expires_at` NULL = 不过期，**过期 = 读时过滤不 purge**（清理走显式 invalidate）；业务表数 132 → 133；`project_id` FK→`projects.id` 的 canonical 收敛缺口记录为 D-15 候选待裁
5. **agent_execution_dependencies**: `id, step_id, depends_on_step_id, created_at`
6. **mcp_execution_audit**: `id, execution_id, tool_version, token_count, success, error, created_at` ~~(extend existing MCPExecution)~~ — **D-09 修正：不建此并行表**；按裁决改为 `mcp_executions` 加列（`tool_version` / `token_count` / `success`，nullable additive；`execution_duration` 映射既有 `duration_ms`），见 §5 修正注与 docs/authorization-decisions-v1.2.md D-09。C-5.1 分片已按修正口径实现（迁移 143001）。

### Existing Table Changes
1. **agent_execution_steps**: Add `order` (int), `relevance_score` (float)
2. **agent_tasks**: Add `budget_exceeded` (boolean), `workflow_id` (int)
3. **mcp_executions**: Add `token_count`, `estimated_cost`, `provider` (extends existing table)
4. **ai_executions**: Add `total_tokens` (nullable Integer, 回填 `total_input_tokens + total_output_tokens`) —— **D-12 落地（C-5.4，迁移 144001）**：修复 Phase B 存量缺陷（`services.py` L115 赋值意图持久化但列不存在静默丢失、L209 `func.sum(AIExecution.total_tokens)` 必 AttributeError → `GET /api/ai/executions` 恒 500，零测试覆盖未暴露）

### Migration Strategy
- Create new tables first
- Add columns in separate migration steps
- Ensure backward compatibility (nullable columns)
- No data loss during migrations

---

## 11. API Impact Analysis

### New Endpoints
```
# Agent Runtime
POST /api/agent/executions/batch/approve
POST /api/agent/executions/batch/reject

# MCP Marketplace
GET /api/mcp/marketplace
POST /api/mcp/tools/{tool_name}/versions
GET /api/mcp/tools/{tool_name}/audit

# MCP Tool Dependency Graph（C-5.2, D-10）
GET /api/mcp/tools/{tool_name}/dependencies
GET /api/mcp/tools/{tool_name}/dependencies/closure
POST /api/mcp/tools/{tool_name}/dependencies
DELETE /api/mcp/tools/{tool_name}/dependencies/{depends_on}
GET /api/mcp/graph/topological

# MCP Tool Composition（C-5.3, D-11）
POST /api/mcp/compositions/execute
GET /api/mcp/compositions/{execution_id}

# AI Gateway
GET /api/ai/budget
PUT /api/ai/budget
（C-5.4, D-12；租户经 canonical require_legacy_tenant；均需 ai.budget.manage）

# Context Intelligence
GET /api/context/cache/{project_id}
POST /api/context/cache/invalidate
GET /api/context/history/{execution_id}
（C-5.6, D-14；租户经 canonical require_legacy_tenant；cache 读只读零权限点，
invalidate 写端点需 context.cache.manage；同挂载面另有 Phase C-3 修复的
四端点：projects/{project_id}、snapshots/{snapshot_id}、
snapshots/execution/{execution_id}、explain/{execution_id}）

# Planner (optional)
POST /api/agent/planner/plan
GET /api/agent/graph/{execution_id}
```

### Security Reuse
- All endpoints use existing security layers (tenant_id, auth)
- No new public endpoints without authentication
- All write operations require appropriate permissions

---

## 12. Migration Requirements

### Phase C-5 Migration Plan
1. **Migration 1**: Create new tables (mcp_tool_versions, context_cache, agent_execution_dependencies)
2. **Migration 2**: Extend existing tables with new columns (agent_execution_steps.order, context_cache, etc.)
3. **Migration 3**: Populate existing data into new tables (tool versions, execution history)
4. **Backward Compatibility**: All new columns are nullable, existing code continues to work

### Downgrade Strategy
- Downgrade migrations cleanly remove new tables/columns
- No data loss during downgrade (new data can be dropped)
- Existing functionality remains intact during rollback

---

## 13. Testing Strategy

### New Test Categories (≥50 additional tests)
1. **Agent Planner Tests**: Task decomposition, validation, state transitions
2. **Execution Graph Tests**: Dependencies, parallel execution, error handling
3. **MCP Marketplace Tests**: Tool versioning, audit, permissions
4. **Multi-Provider Tests**: Routing, fallback, budget enforcement
5. **Context Cache Tests**: Invalidation, tenant isolation, performance
6. **Batch Approval Tests**: Bulk operations, workflow integration

### Test Requirements
- **Zero network calls**: All external API calls mocked or stubbed
- **Database isolation**: Each test uses separate in-memory database
- **Security validation**: All tests verify tenant isolation and RBAC
- **Human Gate enforcement**: All AI outputs still in WAITING_HUMAN state

---

## 14. Risk List

### High Risk Items
1. **Circular Dependencies**: Execution graph could have circular steps → validation required
2. **Budget Enforcement**: Could block legitimate executions → fine-grained control needed
3. **Cache Invalidation**: Could serve stale context → TTL + event-based invalidation
4. **Performance**: Caching could impact read performance → index optimization needed

### Medium Risk Items
1. **Versioning Complexity**: Tool version updates could break existing executions → backward compatibility
2. **Batch Approval**: Could bypass review if not enforced → still require human approval per execution
3. **Cost Accuracy**: Token counting could be inaccurate → double-check with provider

### Low Risk Items
1. **Migration Complexity**: New tables/columns are additive, no data loss
2. **API Changes**: New endpoints only, existing API remains unchanged

---

## Final Recommendation

### C-5 Architecture Feasibility: **PLAN APPROVED**

All requirements can be implemented without bypassing existing security boundaries. The design maintains full compliance with Ironclad Security Model:
- Tenant Isolation: ✅
- RBAC fail closed: ✅
- Canonical Authority: ✅
- AI Gateway Boundary: ✅
- MCP Bound