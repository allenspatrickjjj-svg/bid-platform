# TASK-V1.4.0-WAVE2-IMPLEMENT-007: Phase C-4 Agent + Context + MCP Integration Implementation Plan

## Phase C-4 Baseline Check (已确认通过)
- **Git Branch**: master
- **Git HEAD**: fc732ed99d26227ecb5c0e07a0b3b3cb8a3b85db
- **WAVE1 Sealed**: ✅ `backend/ai/` 目录完全未修改，封版合规
- **Previous Phases**: C-1/C-2/C-3 已完成（MCP Runtime、Agent Runtime、Context Intelligence）
- **Version**: 1.2.0（未修改，禁止 bump）
- **Migration**: 历史迁移未修改，最新 900001（Context Intelligence）

---

## Phase C-4 目标
将 **Agent Runtime + Context Intelligence + MCP Runtime** 三个组件集成，形成完整的 **AI Agent 执行闭环**，支持端到端的 Agent 执行生命周期管理，包含：
1. 端到端执行链路：User Request → Agent Task → Context Builder → Tool Selector → MCP Executor → AI Gateway → Result Collector → Human Gate
2. 完整审计链：Agent Task → Execution Steps → Context Snapshot → Tool Execution → AI Execution
3. 安全边界强制执行：Tenant Isolation、RBAC、AI_GENERATED、Human Gate

---

## 开发范围（严格限定）
### 允许修改的目录
- `backend/agent_runtime/`: 扩展现有 Agent 执行逻辑（集成 Context/MCP）
- `backend/context_intelligence/`: 扩展集成 API 与审计
- `backend/mcp_runtime/`: 扩展 Agent 对 Tool 的调用能力
- `backend/ai_infra/`: 扩展 AI Gateway Integration（Phase B 已完成，仅扩展）
- `backend/routers/`: 新增 Agent + Integration API 端点
- `backend/tests/agent_runtime/`: 新增集成测试
- `backend/tests/context_intelligence/`: 扩展测试用例
- `backend/tests/mcp_runtime/`: 扩展测试用例
- `backend/alembic/versions/`: 新增迁移（独立文件，不修改历史）
- `docs/wave2/`: 新增 Phase C 文档

### 禁止修改的文件（HARD RULE）
- ❌ `backend/ai/`（WAVE1 封版代码，绝对禁止修改）
- ❌ `backend/agent_runtime/` 核心逻辑（仅扩展，不修改已完成的生命周期基础）
- ❌ `backend/mcp_runtime/`（Phase C-1 已完成，只读扩展）
- ❌ `backend/context_intelligence/`（Phase C-3 已完成，只读扩展）
- ❌ 历史 Alembic migration 文件（仅新增迁移）
- ❌ WAVE1 业务核心模型（Project/Tender/BidResult 等）已存在字段

---

## Phase C-4 核心任务（5 个子任务）

### Task C-4.1: Agent + Context + MCP Integration
**职责**:
- 将三个独立组件集成：
  - Agent Task 关联 Context Snapshot（执行前自动创建，执行后记录）
  - Tool Selector 调用 MCP Runtime Tool Registry
  - MCP Executor 执行 Agent 选择的 Tool
  - Result Collector 聚合 Tool 结果，传递至 AI Gateway
  - Human Gate 强制所有输出标记 `AI_GENERATED`，状态 `WAITING_HUMAN`

**执行链路（强制执行）**:
```
User Request
  ↓ (Agent Planner) - 生成执行计划
Agent Task
  ↓ (Context Builder) - 聚合项目上下文
  ↓ (Context Snapshot) - 创建执行快照
  ↓ (Tool Selector) - 选择所需 MCP Tools
  ↓ (MCP Executor) - 执行 Tool 调用
  ↓ (AI Gateway) - 跨 Model Provider 调用
  ↓ (Result Collector) - 聚合结果
  ↓ (Human Gate) - 人工审核闸门，标记 AI_GENERATED/WATING_HUMAN
```

**核心约束**:
- 所有步骤必须记录审计链（agent_task → execution_steps → context_snapshot → tool_execution → ai_execution）
- 必须支持幂等执行（request_id）
- 必须强制执行 Tenant Isolation（所有操作绑定 tenant_id）

### Task C-4.2: API 端点（新增）
**新增 API 端点**:
- `POST /api/agents/tasks`: 创建 Agent 执行任务（自动触发完整执行链路）
- `GET /api/agents/tasks/{id}`: 获取 Agent 任务详情
- `GET /api/agents/tasks/{id}/timeline`: 获取任务执行时间线与审计日志

**API 要求**:
- 强制 Tenant Isolation：所有请求必须绑定 `tenant_id`（通过认证上下文）
- 强制执行 RBAC：权限校验（Agent 执行、Task 访问）
- 强制执行 Human Gate：返回结果默认状态 `WAITING_HUMAN`，标记 `AI_GENERATED`
- 支持幂等：`request_id` 参数，防止重复创建任务

### Task C-4.3: Execution Audit & Observability
**职责**:
- 建立完整审计链，包含：
  - `agent_tasks`: 任务主记录
  - `agent_execution_steps`: 每个执行步骤（planning/tool/aggregation/human_gate）
  - `context_snapshots`: 执行上下文快照（Phase C-3 已实现，扩展关联 Agent 任务）
  - `mcp_executions`: MCP Tool 执行记录
  - `ai_executions`: Phase B AI 执行记录（关联 Agent 任务）

**审计要求**:
- 支持时间线查询
- 支持执行溯源（哪个 Tool 生成了什么结果）
- 支持数据源可解释性（Phase C-3 Context Explainability）
- 所有记录保留不可篡改（仅状态变更，核心数据不可修改）

### Task C-4.4: Permission Boundary Enforcement
**职责**:
- 强制执行多层权限校验：
  1. **Tenant Isolation**: 所有操作绑定 `tenant_id`，跨租户数据拒绝访问
  2. **Agent Permission**: 用户必须有 Agent 执行权限
  3. **Tool Permission**: Agent 选择的 Tool 必须有执行权限（Phase C-1）
  4. **Project Permission**: 任务关联的 Project 必须有权限
  5. **Human Gate**: 所有输出必须经过人工审核，禁止自动应用到业务数据

**安全约束**:
- Fail Closed：权限校验失败立即拒绝，无 fallback
- 所有权限必须通过服务层验证，禁止客户端传递权限信息

### Task C-4.5: Fail Recovery & Idempotency
**职责**:
- 支持 Agent 执行失败恢复（重试机制）
- 幂等执行：`request_id` 唯一键，相同请求不会重复创建
- 步骤级错误处理：单个步骤失败不影响整个任务（支持跳过/重试）
- 状态机管理：任务/步骤状态流转（CREATED → PLANNING → RUNNING → WAITING_HUMAN → COMPLETED/FAILED），不可跳跃

---

## 数据库设计（扩展 C-1/C-2/C-3）
### 新增表（Phase C-4）
1. **`agent_tasks`**: 扩展 Phase C-2 Agent 任务，关联 Context Snapshot
   - `id`, `tenant_id`, `agent_id`, `project_id`
   - `request_id`（幂等键）, `status`
   - `context_snapshot_id`（关联 Context Snapshot）
   - 审计字段：`created_at`, `started_at`, `completed_at`, `duration_ms`

2. **`agent_execution_steps`**: 扩展 Phase C-2 执行步骤，关联 Tool/MCP
   - `id`, `task_id`, `step_type`, `tool_name`, `status`
   - `tool_execution_id`（关联 MCP Execution）
   - 结果与错误信息

### 外键关联
- 所有表必须有 `tenant_id`
- `agent_tasks.agent_id` → `agent_definitions.id`
- `agent_tasks.context_snapshot_id` → `context_snapshots.snapshot_id`
- `agent_execution_steps.tool_execution_id` → `mcp_executions.id`（Phase C-1）

---

## 测试要求（Phase C-4）
### 测试数量目标
- **Unit Tests**: ≥40 个（新增）
- **Integration Tests**: ≥20 个（新增）
- **Security Tests**: ≥15 个（新增）
- **Total**: ≥75+（累计 Phase B/C ≥255+）

### 必测场景
1. **Tenant Isolation**: 跨 Agent/Task/Tool 数据不可见
2. **Agent Lifecycle**: CREATED → PLANNING → RUNNING → WAITING_HUMAN → COMPLETED/FAILED（状态流转正确）
3. **Tool Permission**: Agent 选择无权限 Tool 拒绝
4. **Execution Idempotency**: 相同 `request_id` 不会重复创建任务
5. **Fail Recovery**: 失败步骤可重试，整个任务可恢复
6. **Human Gate**: 输出自动标记 `AI_GENERATED`，默认状态 `WAITING_HUMAN`
7. **Audit Chain**: 完整审计链存在，可追溯每个步骤

---

## 开发步骤（按优先级）
1. **目录结构**
   - `backend/agent_runtime/execution.py`: 执行生命周期管理
   - `backend/agent_runtime/integrator.py`: Agent+Context+MCP 集成
   - `backend/agent_runtime/api.py`: Agent 相关 API
   - `backend/context_intelligence/integrator.py`: Phase C-3 扩展集成
   - `backend/mcp_runtime/integrator.py`: Phase C-1 扩展 Agent 集成
   - `backend/routers/agent.py`: 新增 Agent API 端点

2. **实现核心组件**
   - Agent Execution Lifecycle 与状态机
   - 三大组件集成层（Agent+Context+MCP）
   - 完整审计链记录
   - 权限校验（Tenant/Agent/Tool）

3. **新增 API 端点**
   - `POST /api/agents/tasks`
   - `GET /api/agents/tasks/{id}`
   - `GET /api/agents/tasks/{id}/timeline`

4. **编写测试用例**
   - 覆盖所有必测场景
   - 达到 ≥75 个测试目标

5. **安全验证**
   - 检查 WAVE1 代码未修改
   - 验证所有 Tenant Isolation 强制
   - 确认无明文密钥存储
   - 检查无直接业务数据修改

6. **生成报告**
   - Phase C-4 完成报告，提交 Architecture Controller 审核

---

## Git 规则
- **开发期间**: 允许文件级 `git add`，禁止 `git push`/`tag`/`deploy`
- **提交要求**: 禁止 `git add .`，必须文件级 staging
- **最终提交**: 完成后等待 Architecture Controller 审核，禁止自动推进

---

## HARD STOP
完成 Phase C-4 开发后，**必须等待 Architecture Controller 明确授权**，方可进入 Phase C-5 Business AI Capability Layer 开发。禁止自动推进，禁止跳过审核。
